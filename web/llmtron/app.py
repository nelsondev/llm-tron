"""LLM-Tron control API and static web application."""
import json
import base64
import hashlib
import os
import mimetypes
import re
import statistics
import math
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from urllib.error import URLError

from .training_options import advanced_options
from .store import database, require_project, project_data, project_icon, example_data, import_examples, create_version, canonical, next_example_id
from . import jobs, tasks, optimization, worker_auth, activity_progress, storage_cleanup, validators, chat, export_transfer
from .model_search import search_models
from .export_dataset import export_version
from .validation import validate_label

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(os.environ.get('LLM_TRON_STATIC_DIR', ROOT / 'static'))
MAX_BODY = 8 * 1024 * 1024
MAX_ARTIFACT = 16 * 1024 * 1024
MAX_ARTIFACT_BODY = 24 * 1024 * 1024


def cleanup_selection(db, project_id, data):
    scope=data.get('scope'); search=data.get('search',''); import_id=data.get('import_id')
    if scope not in ('all','import','search') or not isinstance(search,str) or len(search)>200:
        raise ValueError('Choose a valid cleanup scope and search')
    search=search.strip()
    if scope=='search' and not search: raise ValueError('Enter text to search')
    if scope=='import' and (type(import_id) is not int or not db.execute('SELECT 1 FROM imports WHERE id=? AND project_id=?',(import_id,project_id)).fetchone()):
        raise ValueError('Choose an import from this project')
    if scope!='import' and import_id is not None: raise ValueError('Unexpected import')
    if scope=='all' and search: raise ValueError('Search is not allowed when removing all examples')
    db.create_function('casefold',1,lambda value: str(value or '').casefold(),deterministic=True)
    where='e.project_id=?'; params=[project_id]
    if scope=='import': where+=' AND e.import_id=?'; params.append(import_id)
    if search:
        where+=" AND (instr(casefold(e.input),casefold(?))>0 OR instr(casefold(e.output),casefold(?))>0 OR instr(CAST(e.id AS TEXT),?)>0 OR instr(casefold(COALESCE(s.source_id,'')),casefold(?))>0)"
        params.extend([search]*4)
    selection='SELECT e.id FROM examples e LEFT JOIN example_sources s ON s.example_id=e.id WHERE '+where
    hasher=hashlib.sha256(); count=0; samples=[]
    for row in db.execute('SELECT e.id,e.import_id,e.input,e.output,e.label_origin,e.review_state,e.group_key,e.human_verdict,e.human_reviewed_at,s.source_id,s.original_split,s.source_record FROM examples e LEFT JOIN example_sources s ON s.example_id=e.id WHERE '+where+' ORDER BY e.id',params):
        hasher.update(canonical(list(row)).encode('utf-8')); hasher.update(b'\n'); count+=1
        if len(samples)<5: samples.append({'id':row['id'],'input':row['input'][:240],'output':row['output'][:240]})
    versions=[r[0] for r in db.execute('SELECT DISTINCT v.id FROM version_examples ve JOIN versions v ON v.id=ve.version_id WHERE v.project_id=? AND ve.example_id IN ('+selection+') ORDER BY v.id',[project_id,*params])]
    hasher.update(canonical(versions).encode('utf-8'))
    return {'count':count,'examples':samples,'snapshots':len(versions),'token':hasher.hexdigest()},selection,params


def pagination(query):
    """Opt-in pagination; legacy callers without a page retain their response."""
    if 'page' not in query:
        return None
    try:
        page=int(query['page'][0]); size=int(query.get('page_size',['20'])[0])
    except (ValueError,TypeError,IndexError):
        raise ValueError('Invalid pagination')
    if page < 1 or not 1 <= size <= 100:
        raise ValueError('Invalid pagination')
    return page,size


def run_card_summary(db, run_id):
    rows=db.execute('SELECT e.message FROM job_events e JOIN job_attempts a ON a.id=e.attempt_id WHERE a.run_id=? ORDER BY e.id DESC LIMIT 200',(run_id,)).fetchall()
    validation=last_loss=last_step=None
    for row in rows:
        try:
            event=json.loads(row['message'])
            if not isinstance(event,dict): continue
            if validation is None and type(event.get('validation_loss')) in (int,float) and math.isfinite(event['validation_loss']): validation=event['validation_loss']
            if last_loss is None and type(event.get('loss')) in (int,float) and type(event.get('step')) in (int,float) and math.isfinite(event['loss']) and math.isfinite(event['step']): last_loss,last_step=event['loss'],event['step']
            if validation is not None and last_loss is not None: break
        except (ValueError,TypeError): pass
    return {'validationLoss':validation,'lastLoss':last_loss,'lastStep':last_step}


def task_card_summary(row):
    try: payload=json.loads(row['payload'] or '{}')
    except (ValueError,TypeError): payload={}
    try: result=json.loads(row['result'] or '{}')
    except (ValueError,TypeError): result={}
    if not isinstance(payload,dict): payload={}
    if not isinstance(result,dict): result={}
    aggregate=result.get('aggregate') if isinstance(result.get('aggregate'),dict) else {}
    examples=result.get('examples') if isinstance(result.get('examples'),list) else []
    texts=[x for x in examples if isinstance(x,dict) and isinstance(x.get('output'),str) and isinstance(x.get('reference'),str) and isinstance(x.get('metrics'),dict) and 'exact_match' in x['metrics']]
    base=result.get('base_aggregate') if isinstance(result.get('base_aggregate'),dict) else {}
    return {'payload':{k:payload[k] for k in ('version_id','samples','model') if k in payload},'result':{'version_id':result.get('version_id')},'examples':aggregate.get('examples',len(examples) or None),'exact':aggregate.get('exact_match'),'baseExact':base.get('exact_match'),'ignoreCase':sum(x['output'].strip().lower()==x['reference'].strip().lower() for x in texts) if texts and len(texts)==len(examples) else None}


def example_metrics(db, project_id, include_ids=False):
    """Summarize working copies without transferring inputs or source records."""
    counts, reviews, origins, keyed_ids = {}, {}, {}, []
    input_lengths, output_lengths = [0]*5, [0]*5
    def bucket(n): return 0 if n <= 100 else 1 if n <= 500 else 2 if n <= 2000 else 3 if n <= 10000 else 4
    total = 0
    for row in db.execute('SELECT id,input,length(output) AS output_length,review_state,label_origin FROM examples WHERE project_id=?', (project_id,)):
        text = row['input']; key = text.strip(); counts[key] = counts.get(key, 0) + 1
        if include_ids: keyed_ids.append((row['id'], key))
        reviews[row['review_state']] = reviews.get(row['review_state'], 0) + 1
        origins[row['label_origin']] = origins.get(row['label_origin'], 0) + 1
        input_lengths[bucket(len(text))] += 1; output_lengths[bucket(row['output_length'])] += 1; total += 1
    duplicates = {key for key, count in counts.items() if count > 1}
    metrics = {'total':total, 'review_states':reviews, 'label_origins':origins,
               'input_lengths':input_lengths, 'output_lengths':output_lengths,
               'duplicate_count':sum(count for key,count in counts.items() if key in duplicates)}
    if include_ids: metrics['duplicate_ids'] = [row_id for row_id,key in keyed_ids if key in duplicates]
    return metrics, duplicates


def task_with_adapter(db, row, *, include_payload=False):
    """Expose provenance without returning full task inputs in list responses."""
    value=dict(row)
    try: payload=json.loads(value.get('payload') or '{}')
    except (TypeError, ValueError): payload={}
    if not isinstance(payload,dict): payload={}
    attempt=payload.get('adapter_attempt_id')
    value['model']=payload.get('model')
    value['adapter_attempt_id']=attempt if type(attempt) is int else None
    value['adapter_name']=payload.get('adapter_name'); value['adapter_run_id']=payload.get('adapter_run_id')
    value['compare_base']=payload.get('compare_base') is True
    value['adapter_available']=None
    if include_payload and isinstance(value.get('result'),str): value['result_hash']=hashlib.sha256(value['result'].encode('utf-8')).hexdigest()
    if value['adapter_attempt_id'] is not None:
        run=db.execute("""SELECT r.id,r.name,
            (SELECT COUNT(*) FROM job_artifacts f WHERE f.attempt_id=a.id AND f.name IN ('adapter/adapter_config.json','adapter/adapter_model.safetensors')) AS files
            FROM job_attempts a JOIN runs r ON r.id=a.run_id WHERE a.id=?""",(attempt,)).fetchone()
        if run: value['adapter_name']=run['name']; value['adapter_run_id']=run['id']
        value['adapter_available']=bool(run and run['files']==2)
    if not include_payload: value.pop('payload',None)
    return value


def handler_for(db_path):
    class Handler(BaseHTTPRequestHandler):
        def send_json(self, status, value):
            body = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(body)

        def read_json(self, max_bytes=MAX_BODY):
            try:
                if self.headers.get('Content-Type', '').split(';', 1)[0].strip().lower() != 'application/json':
                    raise ValueError('Content-Type must be application/json')
                length = int(self.headers.get('Content-Length', '0'))
                if length <= 0 or length > max_bytes:
                    raise ValueError(f'Request body must be between 1 byte and {max_bytes // (1024 * 1024)} MiB')
                obj = json.loads(self.rfile.read(length))
                if not isinstance(obj, dict):
                    raise ValueError('Expected a JSON object')
                return obj
            except (ValueError, UnicodeDecodeError) as exc:
                raise ValueError(str(exc)) from exc

        def route(self, method):
            parsed = urlparse(self.path)
            path = parsed.path
            if path == '/api/v1/model-search' and method == 'GET':
                query = parse_qs(parsed.query).get('q', [''])[0]
                try:
                    return self.send_json(200, {'models':search_models(query)})
                except (URLError, TimeoutError, OSError, json.JSONDecodeError):
                    return self.send_json(503, {'error':'Model search is unavailable. You can still enter a model and revision manually.'})
            if method == 'GET' and not path.startswith('/api/'):
                if path in ('/', '/settings', '/projects', '/models') or re.fullmatch(r'/projects/[0-9]+(?:/[a-z-]+)?/?', path) or re.fullmatch(r'/collections/[0-9]+/?', path):
                    asset = STATIC / 'index.html'
                elif re.fullmatch(r'/assets/[A-Za-z0-9_.-]+', path):
                    asset = STATIC / path.lstrip('/')
                else:
                    raise LookupError('Not found')
                if not asset.is_file():
                    raise LookupError('Not found')
                content_type = mimetypes.guess_type(asset.name)[0] or 'application/octet-stream'
                body = asset.read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', content_type + '; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.end_headers()
                self.wfile.write(body)
                return
            with database(db_path) as db:
                training_enabled = os.environ.get('LLM_TRON_TRAINING_ENABLED') == '1'
                presence_match=re.fullmatch(r'/api/v1/projects/(\d+)/chat/presence',path)
                if presence_match and method=='POST':
                    pid=int(presence_match.group(1));require_project(db,pid)
                    data=self.read_json();token=data.get('token');active=data.get('active')
                    if not isinstance(token,str) or not re.fullmatch(r'[a-f0-9]{32}',token) or type(active) is not bool:
                        raise ValueError('Invalid chat presence')
                    chat.install(db)
                    db.execute("DELETE FROM chat_presence WHERE updated_at < datetime('now','-90 seconds')")
                    if active:
                        db.execute('INSERT INTO chat_presence(token,project_id) VALUES (?,?) ON CONFLICT(token) DO UPDATE SET updated_at=CURRENT_TIMESTAMP',(token,pid))
                    else:
                        db.execute('DELETE FROM chat_presence WHERE token=? AND project_id=?',(token,pid))
                    db.commit();return self.send_json(200,{'ok':True})
                if path == '/api/v1/settings/gpu':
                    if method == 'PUT':
                        value = self.read_json().get('max_sequence_length')
                        if type(value) is not int or value not in (512,1024,2048,3072):
                            raise ValueError('Choose a supported maximum sequence length')
                        db.execute("INSERT INTO app_settings(key,value) VALUES ('max_sequence_length',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(value),))
                        db.commit()
                    elif method != 'GET':
                        raise LookupError('Not found')
                    row = db.execute("SELECT value FROM app_settings WHERE key='max_sequence_length'").fetchone()
                    return self.send_json(200, {'max_sequence_length':int(row['value']) if row else 3072, 'worker_min_free_mib':2048})
                if path == '/api/v1/stats' and method == 'GET':
                    part = parse_qs(parsed.query).get('part', ['all'])[0]
                    if part not in ('all','overview','activity','breakdown'):
                        raise ValueError('Unknown statistics section')
                    jobs.install(db); tasks.install(db)
                    result = {}
                    if part in ('all','overview'):
                        count_examples = db.execute('SELECT count(*) FROM examples e JOIN projects p ON p.id=e.project_id WHERE p.deleted_at IS NULL').fetchone()[0]
                        training_examples = db.execute("SELECT count(*) FROM version_examples e JOIN versions v ON v.id=e.version_id JOIN projects p ON p.id=v.project_id WHERE p.deleted_at IS NULL AND e.split='train' AND v.id=(SELECT max(v2.id) FROM versions v2 WHERE v2.project_id=v.project_id AND v2.deleted_at IS NULL)").fetchone()[0]
                        count_runs = db.execute("SELECT count(*) FROM runs WHERE status='completed' AND deleted_at IS NULL").fetchone()[0]
                        worker_seconds = db.execute("SELECT COALESCE(SUM(MAX(0,(julianday(updated_at)-julianday(created_at))*86400)),0) FROM job_attempts WHERE state IN ('completed','cancelled','failed','interrupted')").fetchone()[0]
                        steps = db.execute("SELECT COALESCE(SUM(last_step),0) FROM (SELECT MAX(CAST(json_extract(message,'$.step') AS INTEGER)) AS last_step FROM job_events WHERE kind='log' AND json_valid(message) AND json_type(message,'$.step')='integer' GROUP BY attempt_id)").fetchone()[0]
                        result.update(examples=count_examples, training_examples=training_examples, completed_runs=count_runs, worker_seconds=round(worker_seconds), recorded_steps=steps)
                    if part in ('all','activity'):
                        example_days = {r['day']:r['count'] for r in db.execute("SELECT substr(e.created_at,1,10) AS day,count(*) AS count FROM examples e JOIN projects p ON p.id=e.project_id WHERE p.deleted_at IS NULL AND date(e.created_at)>=date('now','-29 days') GROUP BY day")}
                        attempt_days = {r['day']:(r['count'],r['seconds']) for r in db.execute("SELECT substr(updated_at,1,10) AS day,count(*) AS count,COALESCE(SUM(MAX(0,(julianday(updated_at)-julianday(created_at))*86400)),0) AS seconds FROM job_attempts WHERE state='completed' AND date(updated_at)>=date('now','-29 days') GROUP BY day")}
                        step_days = {r['day']:r['count'] for r in db.execute("SELECT substr(created_at,1,10) AS day,count(*) AS count FROM job_events WHERE kind='log' AND date(created_at)>=date('now','-29 days') AND json_valid(message) AND json_type(message,'$.step')='integer' GROUP BY day")}
                        evaluation_days = {r['day']:r['count'] for r in db.execute("SELECT substr(t.updated_at,1,10) AS day,count(*) AS count FROM worker_tasks t JOIN projects p ON p.id=t.project_id WHERE p.deleted_at IS NULL AND t.deleted_at IS NULL AND t.kind='evaluation' AND t.state='completed' AND date(t.updated_at)>=date('now','-29 days') GROUP BY day")}
                        today = datetime.now(timezone.utc).date()
                        daily = []
                        for offset in range(29,-1,-1):
                            day=(today-timedelta(days=offset)).isoformat()
                            completed,seconds=attempt_days.get(day,(0,0))
                            daily.append({'day':day,'examples':example_days.get(day,0),'completed_runs':completed,'step_events':step_days.get(day,0),'worker_seconds':round(seconds),'evaluations':evaluation_days.get(day,0)})
                        result['daily'] = daily
                    if part in ('all','breakdown'):
                        events = [dict(r) for r in db.execute("SELECT substr(e.created_at,1,10) AS day,count(*) AS count FROM examples e JOIN projects p ON p.id=e.project_id WHERE p.deleted_at IS NULL GROUP BY day ORDER BY day DESC LIMIT 30")]
                        origins = [dict(r) for r in db.execute('SELECT label_origin AS name,count(*) AS count FROM examples e JOIN projects p ON p.id=e.project_id WHERE p.deleted_at IS NULL GROUP BY label_origin')]
                        review_states = [dict(r) for r in db.execute("SELECT e.review_state AS name,count(*) AS count FROM examples e JOIN projects p ON p.id=e.project_id WHERE p.deleted_at IS NULL GROUP BY e.review_state ORDER BY count DESC")]
                        run_states = [dict(r) for r in db.execute("SELECT r.status AS name,count(*) AS count FROM runs r JOIN projects p ON p.id=r.project_id WHERE p.deleted_at IS NULL AND r.deleted_at IS NULL GROUP BY r.status ORDER BY count DESC")]
                        evaluation_states = [dict(r) for r in db.execute("SELECT t.state AS name,count(*) AS count FROM worker_tasks t JOIN projects p ON p.id=t.project_id WHERE p.deleted_at IS NULL AND t.deleted_at IS NULL AND t.kind='evaluation' GROUP BY t.state ORDER BY count DESC")]
                        model_runs = [dict(r) for r in db.execute("SELECT r.base_model AS name,count(*) AS count FROM runs r JOIN projects p ON p.id=r.project_id WHERE p.deleted_at IS NULL AND r.deleted_at IS NULL GROUP BY r.base_model ORDER BY count DESC, r.base_model LIMIT 6")]
                        snapshot_splits = [dict(r) for r in db.execute("SELECT e.split AS name,count(*) AS count FROM version_examples e JOIN versions v ON v.id=e.version_id JOIN projects p ON p.id=v.project_id WHERE p.deleted_at IS NULL AND v.id=(SELECT max(v2.id) FROM versions v2 WHERE v2.project_id=v.project_id AND v2.deleted_at IS NULL) GROUP BY e.split")]
                        recent_runs = [dict(r) for r in db.execute("SELECT r.id,r.project_id,r.name,r.base_model,r.status,r.created_at,p.name AS project_name FROM runs r JOIN projects p ON p.id=r.project_id WHERE p.deleted_at IS NULL AND r.deleted_at IS NULL ORDER BY r.id DESC LIMIT 6")]
                        result.update(examples_by_day=list(reversed(events)), label_origins=origins, review_states=review_states, run_states=run_states, evaluation_states=evaluation_states, model_runs=model_runs, snapshot_splits=snapshot_splits, recent_runs=recent_runs)
                    return self.send_json(200, result)
                export_match = re.fullmatch(r'/api/v1/projects/(\d+)/versions/(\d+)/export',path)
                if export_match and method == 'GET':
                    project_id,version_id=map(int,export_match.groups())
                    content=export_version(db,project_id,version_id)
                    self.send_response(200)
                    self.send_header('Content-Type','application/zip')
                    self.send_header('Content-Disposition',f'attachment; filename="llm-tron-dataset-{project_id}-{version_id}.zip"')
                    self.send_header('Content-Length',str(len(content)))
                    self.send_header('X-Content-Type-Options','nosniff')
                    self.end_headers();self.wfile.write(content)
                    return
                if path.startswith('/api/v1/worker/tasks'):
                    if not worker_auth.authorized(db, self.headers.get('Authorization', '')):
                        return self.send_json(401, {'error':'Unauthorized'})
                    if not training_enabled:
                        return self.send_json(503, {'error':'Worker disabled'})
                    jobs.install(db); tasks.install(db); db.commit()
                    if path == '/api/v1/worker/tasks/claim' and method == 'POST':
                        claim=self.read_json(); capabilities=claim.get('capabilities',[])
                        if not isinstance(capabilities,list) or len(capabilities)>16 or any(not isinstance(c,str) or len(c)>80 for c in capabilities): raise ValueError('Invalid worker capabilities')
                        task = tasks.claim(db,capabilities); db.commit()
                        if task and task['payload'].get('adapter_attempt_id'):
                            attempt = task['payload']['adapter_attempt_id'];files = {}
                            try:
                                for filename in ('adapter/adapter_config.json','adapter/adapter_model.safetensors'):
                                    record = db.execute('SELECT * FROM job_artifacts WHERE attempt_id=? AND name=?',(attempt,filename)).fetchone()
                                    artifact_root=Path(db_path).parent/'artifacts';target=artifact_root/str(attempt)/filename
                                    if record is None or artifact_root.is_symlink() or target.parent.is_symlink() or target.parent.parent.is_symlink() or target.is_symlink() or not target.is_file() or target.stat().st_size!=record['size'] or record['size']>MAX_ARTIFACT:
                                        raise ValueError('Adapter artifact is unavailable')
                                    content=target.read_bytes()
                                    if hashlib.sha256(content).hexdigest()!=record['sha256']: raise ValueError('Adapter integrity check failed')
                                    files[Path(filename).name]=base64.b64encode(content).decode('ascii')
                            except (OSError,ValueError):
                                tasks.update(db,task['id'],task['lease'],'failed',error='Adapter files are unavailable or failed integrity verification');db.commit();task=None
                            if task: task['payload']['adapter_files']=files
                        return self.send_json(200, {'task':task})
                    match_export=re.fullmatch(r'/api/v1/worker/tasks/(\d+)/export/(begin|chunk|finish)',path)
                    if match_export and method=='POST':
                        tid=int(match_export.group(1));data=self.read_json(max_bytes=2*1024*1024)
                        with export_transfer.lock(tid):
                            db.commit()
                            if match_export.group(2)!='finish': db.execute('BEGIN IMMEDIATE')
                            result=getattr(export_transfer,match_export.group(2))(db,Path(db_path).parent,tid,data)
                            db.commit()
                        return self.send_json(200,result)
                    match_task = re.fullmatch(r'/api/v1/worker/tasks/(\d+)/update', path)
                    if match_task and method == 'POST':
                        data=self.read_json();tid=int(match_task.group(1));state=tasks.update(db,tid,data.get('lease'),data.get('state'),data.get('result'),data.get('error',''),data.get('progress'))
                        task_row=db.execute('SELECT kind FROM worker_tasks WHERE id=?',(tid,)).fetchone()
                        if task_row and task_row['kind']=='model_export' and state in ('failed','cancelled','interrupted'):
                            storage_cleanup.install(db);db.execute('INSERT OR IGNORE INTO export_cleanup_queue(task_id) VALUES (?)',(tid,))
                        db.commit()
                        if task_row and task_row['kind']=='model_export' and state in ('failed','cancelled','interrupted'): storage_cleanup.clean_web(db,Path(db_path).parent);db.commit()
                        return self.send_json(200, {'ok':True,'state':state})
                    raise LookupError('Not found')
                project_library_match=re.fullmatch(r'/api/v1/projects/(\d+)/(model-library|exports)(?:/(\d+)(?:/(cancel))?)?',path)
                if project_library_match:
                    pid=int(project_library_match.group(1));resource=project_library_match.group(2);identifier=project_library_match.group(3);operation=project_library_match.group(4)
                    require_project(db,pid);jobs.install(db);tasks.install(db)
                    if resource=='model-library' and method=='GET' and not identifier:
                        page,size=pagination(parse_qs(parsed.query)) or (1,12);size=min(size,50)
                        rows=db.execute("""SELECT r.id,r.name,r.base_model,r.config,r.status,r.created_at,a.id AS attempt_id,
                            config.id AS config_id,config.size AS config_size,weights.id AS weights_id,weights.size AS weights_size
                            FROM runs r JOIN job_attempts a ON a.id=(SELECT id FROM job_attempts WHERE run_id=r.id AND state='completed' ORDER BY id DESC LIMIT 1)
                            JOIN job_artifacts config ON config.attempt_id=a.id AND config.name='adapter/adapter_config.json'
                            JOIN job_artifacts weights ON weights.attempt_id=a.id AND weights.name='adapter/adapter_model.safetensors'
                            WHERE r.project_id=? AND r.deleted_at IS NULL AND r.status='completed' ORDER BY r.id DESC""",(pid,))
                        adapters=[];total=0
                        artifact_root=Path(db_path).parent/'artifacts'
                        for row in rows:
                            item=dict(row)
                            files=[{'id':item.pop('config_id'),'name':'adapter/adapter_config.json','size':item.pop('config_size')},
                                   {'id':item.pop('weights_id'),'name':'adapter/adapter_model.safetensors','size':item.pop('weights_size')}]
                            folder=artifact_root/str(item['attempt_id'])/'adapter'
                            try: available=not artifact_root.is_symlink() and not folder.is_symlink() and not folder.parent.is_symlink() and all((artifact_root/str(item['attempt_id'])/file['name']).is_file() and not (artifact_root/str(item['attempt_id'])/file['name']).is_symlink() and (artifact_root/str(item['attempt_id'])/file['name']).stat().st_size==file['size'] for file in files)
                            except OSError: available=False
                            if not available: continue
                            total+=1
                            if not (page-1)*size < total <= page*size: continue
                            try: config=json.loads(item.pop('config'))
                            except (TypeError,ValueError): config={}
                            item['revision']=config.get('model_revision') if isinstance(config,dict) else None
                            item['files']=files;item['available']=True
                            item['size']=sum(file['size'] for file in files)
                            model=db.execute('SELECT status,deleted_at FROM model_catalog WHERE model=? AND revision=?',(item['base_model'],item['revision'])).fetchone() if item['revision'] else None
                            item['base_status']=('removed' if model and model['deleted_at'] else model['status'] if model else 'unregistered')
                            adapters.append(item)
                        return self.send_json(200,{'adapters':adapters,'total':total,'page':page,'page_size':size})
                    if resource=='exports' and method=='GET' and not identifier:
                        page,size=pagination(parse_qs(parsed.query)) or (1,12);size=min(size,50)
                        total=db.execute("SELECT count(*) FROM worker_tasks WHERE project_id=? AND kind='model_export' AND deleted_at IS NULL",(pid,)).fetchone()[0]
                        rows=db.execute("""SELECT t.id,t.state,t.error,t.progress,t.created_at,t.updated_at,t.payload,e.size,e.sha256,e.complete
                            FROM worker_tasks t LEFT JOIN model_exports e ON e.task_id=t.id WHERE t.project_id=? AND t.kind='model_export' AND t.deleted_at IS NULL ORDER BY t.id DESC LIMIT ? OFFSET ?""",(pid,size,(page-1)*size)).fetchall()
                        exports=[]
                        for row in rows:
                            item=dict(row);payload=json.loads(item.pop('payload'));item.update({k:payload.get(k) for k in ('model','revision','adapter_run_id','adapter_attempt_id','adapter_name')});exports.append(item)
                        return self.send_json(200,{'exports':exports,'total':total,'page':page,'page_size':size,'max_bytes':export_transfer.maximum_size()})
                    if resource=='exports' and method=='POST' and not identifier:
                        if not training_enabled: return self.send_json(503,{'error':'Worker disabled'})
                        data=self.read_json();run_id=data.get('run_id')
                        if type(run_id) is not int: raise ValueError('Choose a completed training run')
                        db.commit();db.execute('BEGIN IMMEDIATE')
                        run=db.execute("SELECT * FROM runs WHERE id=? AND project_id=? AND status='completed' AND deleted_at IS NULL",(run_id,pid)).fetchone()
                        if not run: raise ValueError('Completed run not found')
                        try: config=json.loads(run['config']);revision=config.get('model_revision')
                        except (TypeError,ValueError,AttributeError): revision=None
                        if not isinstance(revision,str) or not re.fullmatch(r'[0-9a-f]{40}',revision): raise ValueError('A pinned model revision is required for export')
                        attempt=db.execute("SELECT id FROM job_attempts WHERE run_id=? AND state='completed' ORDER BY id DESC LIMIT 1",(run_id,)).fetchone()
                        if not attempt: raise ValueError('Completed adapter is unavailable')
                        for filename in ('adapter/adapter_config.json','adapter/adapter_model.safetensors'):
                            file=db.execute('SELECT sha256,size FROM job_artifacts WHERE attempt_id=? AND name=?',(attempt['id'],filename)).fetchone();artifact_root=Path(db_path).parent/'artifacts';target=artifact_root/str(attempt['id'])/filename
                            if not file or artifact_root.is_symlink() or target.parent.is_symlink() or target.parent.parent.is_symlink() or target.is_symlink() or not target.is_file() or target.stat().st_size!=file['size'] or file['size']>MAX_ARTIFACT or hashlib.sha256(target.read_bytes()).hexdigest()!=file['sha256']: raise ValueError('A complete integrity-checked adapter is required')
                        if db.execute("SELECT 1 FROM worker_tasks WHERE project_id=? AND kind='model_export' AND state IN ('queued','running','cancelling') AND json_valid(payload) AND json_extract(payload,'$.adapter_run_id')=? LIMIT 1",(pid,run_id)).fetchone(): raise ValueError('An export for this adapter is already queued or running')
                        payload={'model':run['base_model'],'revision':revision,'adapter_attempt_id':attempt['id'],'adapter_run_id':run_id,'adapter_name':run['name'],'max_bytes':export_transfer.maximum_size()}
                        tid=tasks.next_task_id(db);db.execute("INSERT INTO worker_tasks(id,project_id,kind,payload) VALUES (?,?,'model_export',?)",(tid,pid,canonical(payload)));db.commit()
                        return self.send_json(201,{'id':tid,'state':'queued'})
                    if resource=='exports' and identifier:
                        tid=int(identifier);row=db.execute("SELECT state FROM worker_tasks WHERE id=? AND project_id=? AND kind='model_export' AND deleted_at IS NULL",(tid,pid)).fetchone()
                        if not row: raise LookupError('Export not found')
                        if method=='POST' and operation=='cancel':
                            self.read_json();db.commit();db.execute('BEGIN IMMEDIATE')
                            current=db.execute("SELECT state FROM worker_tasks WHERE id=? AND project_id=? AND kind='model_export'",(tid,pid)).fetchone()
                            if not current or current['state'] not in ('queued','running'): raise ValueError('Export is not active')
                            state='cancelled' if current['state']=='queued' else 'cancelling';db.execute('UPDATE worker_tasks SET state=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',(state,tid));db.commit();return self.send_json(200,{'state':state})
                        if method=='DELETE' and not operation:
                            db.commit();db.execute('BEGIN IMMEDIATE');row=db.execute("SELECT state FROM worker_tasks WHERE id=? AND project_id=? AND kind='model_export'",(tid,pid)).fetchone()
                            if not row: raise LookupError('Export not found')
                            if row['state'] in ('queued','running','cancelling'): raise ValueError('Cancel the export and wait for it to stop')
                            storage_cleanup.install(db);db.execute('INSERT OR IGNORE INTO export_cleanup_queue(task_id) VALUES (?)',(tid,));db.execute('INSERT OR IGNORE INTO task_cleanup_queue(task_id) VALUES (?)',(tid,));db.execute('UPDATE task_counter SET value=MAX(value,?) WHERE id=1',(tid,));db.execute('DELETE FROM worker_tasks WHERE id=?',(tid,));db.commit();storage_cleanup.clean_web(db,Path(db_path).parent);db.commit();return self.send_json(200,{'ok':True})
                    raise LookupError('Not found')
                library_match=re.fullmatch(r'/api/v1/validator-library(?:/(\d+|validate))?',path)
                if library_match:
                    entry=library_match.group(1);tasks.install(db)
                    if entry=='validate' and method=='POST':
                        data=self.read_json(max_bytes=256*1024);definition=validators.validate_portable(data.get('definition'))
                        return self.send_json(200,{'definition':json.loads(definition)})
                    if entry is None and method=='GET':
                        rows=db.execute('SELECT id,name,revision,created_at,updated_at FROM validator_library ORDER BY updated_at DESC,id DESC LIMIT 500').fetchall()
                        return self.send_json(200,{'graphs':[dict(row) for row in rows]})
                    if entry is None and method=='POST':
                        data=self.read_json(max_bytes=256*1024);name=data.get('name')
                        if not isinstance(name,str) or not 1<=len(name.strip())<=100: raise ValueError('Enter a graph name up to 100 characters')
                        definition=validators.validate_portable(data.get('definition'))
                        row_id=db.execute('INSERT INTO validator_library(name,definition) VALUES (?,?)',(name.strip(),definition)).lastrowid;db.commit()
                        return self.send_json(201,{'id':row_id,'revision':1})
                    if entry and entry!='validate':
                        entry_id=int(entry)
                        if method=='GET':
                            row=db.execute('SELECT * FROM validator_library WHERE id=?',(entry_id,)).fetchone()
                            if not row: raise LookupError('Saved graph not found')
                            result=dict(row);result['definition']=json.loads(result['definition']);return self.send_json(200,result)
                        if method in ('PUT','DELETE'):
                            data=self.read_json(max_bytes=256*1024);expected=data.get('revision')
                            if type(expected) is not int or expected<1: raise ValueError('Invalid graph revision')
                            if method=='PUT':
                                name=data.get('name')
                                if not isinstance(name,str) or not 1<=len(name.strip())<=100: raise ValueError('Enter a graph name up to 100 characters')
                                definition=validators.validate_portable(data.get('definition'))
                            db.commit();db.execute('BEGIN IMMEDIATE')
                            row=db.execute('SELECT revision FROM validator_library WHERE id=?',(entry_id,)).fetchone()
                            if not row: db.rollback();raise LookupError('Saved graph not found')
                            if row['revision']!=expected:
                                db.rollback();return self.send_json(409,{'error':'This saved graph changed elsewhere. Refresh the library and try again.'})
                            if method=='DELETE':
                                db.execute('DELETE FROM validator_library WHERE id=?',(entry_id,));db.commit();return self.send_json(200,{'ok':True})
                            revision=expected+1
                            db.execute('UPDATE validator_library SET name=?,definition=?,revision=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',(name.strip(),definition,revision,entry_id));db.commit()
                            return self.send_json(200,{'id':entry_id,'revision':revision})
                    raise LookupError('Not found')
                project_validator_match=re.fullmatch(r'/api/v1/projects/(\d+)/validator',path)
                if project_validator_match:
                    pid=int(project_validator_match.group(1));require_project(db,pid);tasks.install(db)
                    if method=='GET':
                        row=db.execute('SELECT definition,revision FROM project_validator WHERE project_id=?',(pid,)).fetchone()
                        if row: return self.send_json(200,{'definition':json.loads(row['definition']),'revision':row['revision']})
                        legacy=db.execute('SELECT v.definition FROM validator_chains c JOIN validator_chain_versions v ON v.chain_id=c.id WHERE c.project_id=? ORDER BY c.id DESC,v.version DESC LIMIT 1',(pid,)).fetchone()
                        return self.send_json(200,{'definition':json.loads(legacy['definition']) if legacy else {'graph':1,'steps':[],'edges':[]},'revision':0})
                    if method=='PUT':
                        data=self.read_json();expected=data.get('revision')
                        if type(expected) is not int or expected<0: raise ValueError('Invalid validator revision')
                        definition=validators.validate_draft(data.get('definition'))
                        db.commit();db.execute('BEGIN IMMEDIATE')
                        row=db.execute('SELECT revision FROM project_validator WHERE project_id=?',(pid,)).fetchone();current=row['revision'] if row else 0
                        if expected!=current:
                            db.rollback();return self.send_json(409,{'error':'This validator was changed in another tab. Reload to see the latest version.'})
                        revision=current+1
                        db.execute('INSERT INTO project_validator(project_id,definition,revision) VALUES (?,?,?) ON CONFLICT(project_id) DO UPDATE SET definition=excluded.definition,revision=excluded.revision,updated_at=CURRENT_TIMESTAMP',(pid,definition,revision));db.commit()
                        return self.send_json(200,{'revision':revision})
                    raise LookupError('Not found')
                chain_match=re.fullmatch(r'/api/v1/projects/(\d+)/validators(?:/(\d+)(?:/versions/(\d+))?)?',path)
                analysis_match=re.fullmatch(r'/api/v1/projects/(\d+)/tasks/(\d+)/validator-analyses(?:/(\d+))?',path)
                comparison_examples_match=re.fullmatch(r'/api/v1/projects/(\d+)/tasks/(\d+)/examples',path)
                if comparison_examples_match and method=='GET':
                    pid,tid=map(int,comparison_examples_match.groups());require_project(db,pid);tasks.install(db)
                    task=db.execute("SELECT result,state FROM worker_tasks WHERE id=? AND project_id=? AND kind='evaluation' AND deleted_at IS NULL",(tid,pid)).fetchone()
                    if not task: raise LookupError('Evaluation not found')
                    if task['state']!='completed' or not task['result']: raise ValueError('Wait for the evaluation to complete')
                    query=parse_qs(parsed.query);page,size=pagination(query) or (1,10)
                    if size>20: raise ValueError('Page size must be 20 or less')
                    search=query.get('search',[''])[0].strip().casefold();choice=query.get('review',['all'])[0]
                    if len(search)>200 or choice not in ('all','unreviewed','reviewed','base','adapter','both_good','both_bad','skip'): raise ValueError('Invalid comparison filter')
                    result=json.loads(task['result']);examples=result.get('examples',[]) if isinstance(result,dict) else []
                    if not isinstance(examples,list): examples=[]
                    result_hash=hashlib.sha256(task['result'].encode('utf-8')).hexdigest()
                    judgments={row['example_id']:row['choice'] for row in db.execute('SELECT example_id,choice FROM evaluation_judgments WHERE task_id=? AND result_hash=?',(tid,result_hash))}
                    counts={key:0 for key in ('base','adapter','both_good','both_bad','skip')}
                    for value in judgments.values():
                        if value in counts: counts[value]+=1
                    def matches(item):
                        if not isinstance(item,dict): return False
                        verdict=judgments.get(item.get('example_id'))
                        if choice=='unreviewed' and verdict is not None: return False
                        if choice=='reviewed' and (verdict is None or verdict=='skip'): return False
                        if choice not in ('all','unreviewed','reviewed') and verdict!=choice: return False
                        if not search: return True
                        base=item.get('base') if isinstance(item.get('base'),dict) else {}
                        return any(search in str(value or '').casefold() for value in (item.get('example_id'),item.get('input'),item.get('reference'),item.get('output'),base.get('output')))
                    selected=[item for item in examples if matches(item)]
                    return self.send_json(200,{'examples':selected[(page-1)*size:page*size], 'total':len(selected),'page':page,'page_size':size,
                        'sample_total':len(examples),'counts':counts,'judgments':judgments,'result_hash':result_hash})
                judgment_match=re.fullmatch(r'/api/v1/projects/(\d+)/tasks/(\d+)/judgments(?:/(\d+))?',path)
                if judgment_match:
                    pid,tid=map(int,judgment_match.group(1,2));eid=judgment_match.group(3);require_project(db,pid);tasks.install(db)
                    task=db.execute("SELECT result,state FROM worker_tasks WHERE id=? AND project_id=? AND kind='evaluation' AND deleted_at IS NULL",(tid,pid)).fetchone()
                    if not task: raise LookupError('Evaluation not found')
                    if task['state']!='completed' or not task['result']: raise ValueError('Wait for the evaluation to complete')
                    result_hash=hashlib.sha256(task['result'].encode('utf-8')).hexdigest()
                    if method=='GET' and not eid:
                        return self.send_json(200,{'judgments':[dict(row) for row in db.execute('SELECT example_id,choice,updated_at FROM evaluation_judgments WHERE task_id=? AND result_hash=? ORDER BY example_id',(tid,result_hash))]})
                    if method=='PUT' and eid:
                        data=self.read_json();choice=data.get('choice')
                        if choice not in ('base','adapter','both_good','both_bad','skip'): raise ValueError('Invalid review choice')
                        if data.get('result_hash')!=result_hash: raise ValueError('Evaluation results changed; reload before reviewing')
                        result=json.loads(task['result']);examples=result.get('examples',[]) if isinstance(result,dict) else []
                        if not isinstance(result,dict) or not isinstance(result.get('base_aggregate'),dict) or not isinstance(examples,list) or not any(isinstance(x,dict) and x.get('example_id')==int(eid) and isinstance(x.get('base'),dict) for x in examples): raise ValueError('This example has no paired outputs')
                        db.commit();db.execute('BEGIN IMMEDIATE')
                        current=db.execute('SELECT result,state FROM worker_tasks WHERE id=? AND project_id=? AND deleted_at IS NULL',(tid,pid)).fetchone()
                        if not current or current['state']!='completed' or current['result']!=task['result']: raise ValueError('Evaluation changed; reload before reviewing')
                        db.execute('INSERT INTO evaluation_judgments(task_id,example_id,choice,result_hash) VALUES (?,?,?,?) ON CONFLICT(task_id,example_id) DO UPDATE SET choice=excluded.choice,result_hash=excluded.result_hash,updated_at=CURRENT_TIMESTAMP',(tid,int(eid),choice,result_hash));db.commit()
                        return self.send_json(200,{'example_id':int(eid),'choice':choice})
                    raise LookupError('Not found')
                if chain_match or analysis_match:
                    match=chain_match or analysis_match;pid=int(match.group(1));require_project(db,pid);tasks.install(db)
                    if chain_match:
                        cid=chain_match.group(2);version=chain_match.group(3)
                        if method=='GET' and not cid:
                            chains=[]
                            for row in db.execute('SELECT * FROM validator_chains WHERE project_id=? ORDER BY id DESC',(pid,)):
                                item=dict(row);versions=db.execute('SELECT version,created_at FROM validator_chain_versions WHERE chain_id=? ORDER BY version DESC',(row['id'],)).fetchall();item['versions']=[dict(v) for v in versions];chains.append(item)
                            return self.send_json(200,{'chains':chains})
                        if method=='GET' and cid and version:
                            row=db.execute('SELECT v.* FROM validator_chain_versions v JOIN validator_chains c ON c.id=v.chain_id WHERE c.project_id=? AND c.id=? AND v.version=?',(pid,cid,version)).fetchone()
                            if not row: raise LookupError('Validator version not found')
                            item=dict(row);item['definition']=json.loads(item['definition']);return self.send_json(200,item)
                        if method=='DELETE' and cid and not version:
                            db.commit();db.execute('BEGIN IMMEDIATE')
                            if not db.execute('DELETE FROM validator_chains WHERE id=? AND project_id=?',(cid,pid)).rowcount: raise LookupError('Validator chain not found')
                            db.commit();return self.send_json(200,{'ok':True})
                        if method=='POST' and not version:
                            data=self.read_json();name=data.get('name');definition=validators.validate_definition(data.get('definition'))
                            if not isinstance(name,str) or not 1<=len(name.strip())<=120: raise ValueError('Enter a chain name')
                            db.commit();db.execute('BEGIN IMMEDIATE')
                            if cid:
                                chain=db.execute('SELECT id FROM validator_chains WHERE id=? AND project_id=?',(cid,pid)).fetchone()
                                if not chain: raise LookupError('Validator chain not found')
                                latest=db.execute('SELECT MAX(version) FROM validator_chain_versions WHERE chain_id=?',(cid,)).fetchone()[0]
                                if type(data.get('expected_version')) is not int or data['expected_version']!=latest: raise ValueError('This chain changed; reload before saving a new version')
                                db.execute('UPDATE validator_chains SET name=? WHERE id=?',(name.strip(),cid));next_version=latest+1
                            else:
                                cid=db.execute('INSERT INTO validator_chains(project_id,name) VALUES (?,?)',(pid,name.strip())).lastrowid;next_version=1
                            db.execute('INSERT INTO validator_chain_versions(chain_id,version,definition) VALUES (?,?,?)',(cid,next_version,canonical(definition)));db.commit()
                            return self.send_json(201,{'id':int(cid),'version':next_version})
                    else:
                        tid=int(analysis_match.group(2));aid=analysis_match.group(3)
                        task=db.execute("SELECT id,result,state FROM worker_tasks WHERE id=? AND project_id=? AND kind='evaluation' AND deleted_at IS NULL",(tid,pid)).fetchone()
                        if not task: raise LookupError('Evaluation not found')
                        if method=='GET' and not aid:
                            return self.send_json(200,{'analyses':[dict(r) for r in db.execute('SELECT id,name,result_hash,created_at FROM validator_analyses WHERE task_id=? ORDER BY id DESC',(tid,))]})
                        if method=='GET' and aid:
                            row=db.execute('SELECT * FROM validator_analyses WHERE id=? AND task_id=?',(aid,tid)).fetchone()
                            if not row: raise LookupError('Analysis not found')
                            item=dict(row);item['definition']=json.loads(item['definition']);item['results']=json.loads(item['results']);return self.send_json(200,item)
                        if method=='DELETE' and aid:
                            db.commit();db.execute('BEGIN IMMEDIATE')
                            if not db.execute('DELETE FROM validator_analyses WHERE id=? AND task_id=?',(aid,tid)).rowcount: raise LookupError('Analysis not found')
                            db.commit();return self.send_json(200,{'ok':True})
                        if method=='POST' and not aid:
                            data=self.read_json();name=data.get('name');definition=validators.validate_definition(data.get('definition'))
                            if not isinstance(name,str) or not 1<=len(name.strip())<=120: raise ValueError('Enter an analysis name')
                            if task['state']!='completed' or not task['result']: raise ValueError('Wait for the evaluation to complete')
                            result_hash=hashlib.sha256(task['result'].encode('utf-8')).hexdigest()
                            if data.get('result_hash')!=result_hash: raise ValueError('Evaluation results changed; reload before saving')
                            result=json.loads(task['result']);examples=result.get('examples') if isinstance(result,dict) else None
                            if not isinstance(examples,list): raise ValueError('Evaluation has no saved examples')
                            encoded=validators.validate_results(data.get('results'),definition,examples,isinstance(result.get('base_aggregate'),dict))
                            db.commit();db.execute('BEGIN IMMEDIATE')
                            current=db.execute('SELECT result,state FROM worker_tasks WHERE id=? AND project_id=? AND deleted_at IS NULL',(tid,pid)).fetchone()
                            if not current or current['state']!='completed' or current['result']!=task['result']: raise ValueError('Evaluation changed; reload before saving')
                            aid=db.execute('INSERT INTO validator_analyses(task_id,name,definition,results,result_hash,engine_version) VALUES (?,?,?,?,?,?)',(tid,name.strip(),canonical(definition),encoded,result_hash,('llmtron-validator-graph-v1/quickjs-0.31.0' if definition.get('graph')==1 else 'llmtron-validator-v1/quickjs-0.31.0'))).lastrowid;db.commit()
                            return self.send_json(201,{'id':aid})
                    raise LookupError('Not found')
                conversation_match=re.fullmatch(r'/api/v1/projects/(\d+)/conversations(?:/(\d+))?',path)
                if conversation_match:
                    pid=int(conversation_match.group(1)); cid=conversation_match.group(2); require_project(db,pid); tasks.install(db)
                    if method=='GET' and not cid:
                        paging=pagination(parse_qs(parsed.query)) or (1,30); page,size=paging
                        total=db.execute('SELECT count(*) FROM chat_conversations WHERE project_id=?',(pid,)).fetchone()[0]
                        rows=db.execute("""SELECT c.id,c.title,c.created_at,c.updated_at,
                            (SELECT COALESCE(t.state,turn.state) FROM chat_turns turn LEFT JOIN worker_tasks t ON t.id=turn.task_id WHERE turn.conversation_id=c.id ORDER BY turn.id DESC LIMIT 1) AS latest_state
                            FROM chat_conversations c WHERE c.project_id=? ORDER BY c.updated_at DESC,c.id DESC LIMIT ? OFFSET ?""",(pid,size,(page-1)*size)).fetchall()
                        return self.send_json(200,{'conversations':[dict(row) for row in rows],'total':total,'page':page,'page_size':size})
                    if method=='POST' and not cid:
                        data=self.read_json(); prompt=data.get('system_prompt','')
                        if not isinstance(prompt,str) or len(prompt)>50000: raise ValueError('Invalid system prompt')
                        cur=db.execute('INSERT INTO chat_conversations(project_id,system_prompt) VALUES (?,?)',(pid,prompt));db.commit()
                        return self.send_json(201,dict(chat.get(db,pid,cur.lastrowid)))
                    if cid and method=='GET':
                        conversation=chat.get(db,pid,int(cid));query=parse_qs(parsed.query);raw=query.get('before',[None])[0]
                        if raw is not None and (not raw.isdigit() or int(raw)<1): raise ValueError('Invalid conversation cursor')
                        key=query.get('request_key',[None])[0]
                        if key is not None:
                            if not re.fullmatch(r'[A-Za-z0-9_-]{16,80}',key): raise ValueError('Invalid request identifier')
                            row=db.execute('''SELECT c.*,COALESCE(t.state,c.state) AS current_state,COALESCE(t.error,c.error) AS current_error
                                FROM chat_turns c LEFT JOIN worker_tasks t ON t.id=c.task_id WHERE c.conversation_id=? AND c.request_key=?''',(int(cid),key)).fetchone()
                            return self.send_json(200,{'conversation':dict(conversation),'turns':[dict(row)] if row else [],'has_more':False,'next_before':None})
                        turns,more=chat.conversation_turns(db,int(cid),20,int(raw) if raw else None)
                        return self.send_json(200,{'conversation':dict(conversation),'turns':turns,'has_more':more,'next_before':turns[0]['id'] if more and turns else None})
                    if cid and method=='PUT':
                        data=self.read_json();name=chat.title(data.get('title'));chat.get(db,pid,int(cid))
                        db.execute('UPDATE chat_conversations SET title=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',(name,int(cid)));db.commit()
                        return self.send_json(200,dict(chat.get(db,pid,int(cid))))
                    if cid and method=='DELETE':
                        db.commit();db.execute('BEGIN IMMEDIATE');chat.remove(db,pid,int(cid));db.commit()
                        return self.send_json(200,{'ok':True})
                    raise ValueError('Unsupported conversation operation')
                if re.fullmatch(r'/api/v1/models(?:/\d+)?',path) or re.fullmatch(r'/api/v1/projects/\d+/tasks(?:/\d+(?:/(?:cancel|rerun))?)?',path):
                    tasks.install(db); jobs.install(db)
                    if method == 'POST' and not training_enabled:
                        return self.send_json(503,{'error':'Training is disabled'})
                    match_model = re.fullmatch(r'/api/v1/models/(\d+)',path)
                    if match_model and method == 'DELETE':
                        mid=int(match_model.group(1));db.commit();db.execute('BEGIN IMMEDIATE')
                        row=db.execute('SELECT status FROM model_catalog WHERE id=? AND deleted_at IS NULL',(mid,)).fetchone()
                        if not row: raise LookupError('Model not found')
                        if row['status']=='pending': raise ValueError('Wait for the model check to finish before removing it')
                        db.execute('UPDATE model_catalog SET deleted_at=CURRENT_TIMESTAMP WHERE id=?',(mid,));db.commit();return self.send_json(200,{'ok':True})
                    if match_model: raise LookupError('Not found')
                    if path == '/api/v1/models':
                        if method == 'GET':
                            return self.send_json(200,{'models':[dict(r) for r in db.execute('SELECT * FROM model_catalog WHERE deleted_at IS NULL ORDER BY id DESC')]})
                        data=self.read_json(); model,revision=data.get('model'),data.get('revision')
                        if not isinstance(model,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*',model) or not isinstance(revision,str) or not re.fullmatch(r'[0-9a-f]{40}',revision):
                            raise ValueError('Enter a Hugging Face model ID and its full 40-character commit revision')
                        existing=db.execute('SELECT * FROM model_catalog WHERE model=? AND revision=?',(model,revision)).fetchone()
                        if existing and existing['deleted_at'] and existing['status']=='verified':
                            db.execute('UPDATE model_catalog SET deleted_at=NULL WHERE id=?',(existing['id'],));db.commit()
                            return self.send_json(200,dict(db.execute('SELECT * FROM model_catalog WHERE id=?',(existing['id'],)).fetchone()))
                        if existing and existing['status']!='failed': raise ValueError('This model revision is already registered')
                        if existing:
                            mid=existing['id'];db.execute("UPDATE model_catalog SET status='pending',detail='',deleted_at=NULL WHERE id=?",(mid,))
                        else:
                            cur=db.execute('INSERT INTO model_catalog(model,revision) VALUES (?,?)',(model,revision));mid=cur.lastrowid
                        db.execute("INSERT INTO worker_tasks(id,kind,payload) VALUES (?,'model_check',?)",(tasks.next_task_id(db),canonical({'model':model,'revision':revision,'catalog_id':mid}),)); db.commit()
                        return self.send_json(201,dict(db.execute('SELECT * FROM model_catalog WHERE id=?',(mid,)).fetchone()))
                    match = re.fullmatch(r'/api/v1/projects/(\d+)/tasks(?:/(\d+)(/(?:cancel|rerun))?)?',path); pid=int(match.group(1)); tid=match.group(2); cancel=match.group(3); require_project(db,pid)
                    if tid and method=='POST' and cancel == '/rerun':
                        original=db.execute("SELECT * FROM worker_tasks WHERE id=? AND project_id=? AND deleted_at IS NULL",(tid,pid)).fetchone()
                        if not original: raise LookupError('Evaluation not found')
                        if original['kind'] != 'evaluation' or original['state'] not in ('completed','failed','interrupted','cancelled'):
                            raise ValueError('Only finished evaluations can be run again')
                        self.read_json()
                        db.commit(); db.execute('BEGIN IMMEDIATE')
                        original=db.execute("SELECT * FROM worker_tasks WHERE id=? AND project_id=? AND deleted_at IS NULL",(tid,pid)).fetchone()
                        if not original: raise LookupError('Evaluation not found')
                        old_payload=json.loads(original['payload']); adapter_id=old_payload.get('adapter_attempt_id')
                        if adapter_id and not all(db.execute('SELECT 1 FROM job_artifacts WHERE attempt_id=? AND name=?',(adapter_id,'adapter/'+filename)).fetchone() for filename in ('adapter_config.json','adapter_model.safetensors')):
                            raise ValueError('This adapter was removed; choose another adapter for a new evaluation')
                        if adapter_id: old_payload['compare_base']=True
                        cur=db.execute("INSERT INTO worker_tasks(id,project_id,kind,payload) VALUES (?,?,'evaluation',?)",(tasks.next_task_id(db),pid,canonical(old_payload)))
                        db.commit(); return self.send_json(201,{'id':cur.lastrowid,'state':'queued'})
                    if tid and (method=='DELETE' or (method=='POST' and cancel)):
                        db.commit();db.execute('BEGIN IMMEDIATE')
                        row=db.execute('SELECT state FROM worker_tasks WHERE id=? AND project_id=? AND deleted_at IS NULL',(tid,pid)).fetchone()
                        if not row: raise LookupError('Evaluation not found')
                        if method=='DELETE':
                            if row['state'] in ('queued','running','cancelling'): raise ValueError('Cancel this task and wait for it to stop before removing it')
                            storage_cleanup.install(db)
                            db.execute('UPDATE task_counter SET value=MAX(value,?) WHERE id=1',(int(tid),))
                            db.execute('INSERT OR IGNORE INTO task_cleanup_queue(task_id) VALUES (?)',(int(tid),))
                            db.execute('INSERT OR IGNORE INTO export_cleanup_queue(task_id) VALUES (?)',(int(tid),))
                            db.execute('DELETE FROM worker_tasks WHERE id=?',(tid,))
                        elif row['state']=='queued': db.execute("UPDATE worker_tasks SET state='cancelled',updated_at=CURRENT_TIMESTAMP WHERE id=?",(tid,))
                        elif row['state']=='running': db.execute("UPDATE worker_tasks SET state='cancelling',updated_at=CURRENT_TIMESTAMP WHERE id=?",(tid,))
                        else: raise ValueError('Task cannot be cancelled in its current state')
                        db.commit();return self.send_json(200,{'ok':True})
                    if method=='GET':
                        if tid:
                            row=db.execute('SELECT * FROM worker_tasks WHERE id=? AND project_id=? AND deleted_at IS NULL',(tid,pid)).fetchone()
                            if not row: raise LookupError('Task not found')
                            if parse_qs(parsed.query).get('summary') == ['1']:
                                return self.send_json(200,{'summary':task_card_summary(row)})
                            value=task_with_adapter(db,row,include_payload=True)
                            if row['kind']=='evaluation' and parse_qs(parsed.query).get('view')==['overview']:
                                try: payload=json.loads(value.get('payload') or '{}')
                                except (ValueError,TypeError): payload={}
                                if not isinstance(payload,dict): payload={}
                                payload.pop('examples',None);value['payload']=canonical(payload)
                                try: result=json.loads(value.get('result') or '{}')
                                except (ValueError,TypeError): result={}
                                if not isinstance(result,dict): result={}
                                result.pop('examples',None);value['result']=canonical(result)
                                version=db.execute('SELECT name FROM versions WHERE id=? AND project_id=?',(payload.get('version_id'),pid)).fetchone()
                                value['dataset_name']=version['name'] if version else None
                            if row['kind']=='playground':
                                turn=db.execute('SELECT output,stream_seq FROM chat_turns WHERE task_id=?',(tid,)).fetchone()
                                if turn: value['partial_output']=turn['output'];value['stream_seq']=turn['stream_seq']
                            return self.send_json(200,value)
                        query=parse_qs(parsed.query); paging=pagination(query)
                        kind=query.get('kind',[''])[0]
                        if kind not in ('','evaluation','playground'): raise ValueError('Invalid task kind')
                        where='project_id=? AND deleted_at IS NULL'+(' AND kind=?' if kind else '')
                        args=(pid,kind) if kind else (pid,)
                        total=db.execute('SELECT count(*) FROM worker_tasks WHERE '+where,args).fetchone()[0] if paging else None
                        page,size=paging if paging else (1,100)
                        rows=db.execute('SELECT id,kind,state,error,progress,payload,created_at,updated_at FROM worker_tasks WHERE '+where+' ORDER BY id DESC LIMIT ? OFFSET ?',(*args,size,(page-1)*size)).fetchall()
                        result={'tasks':[task_with_adapter(db,r) for r in rows]}
                        if paging: result.update(total=total,page=page,page_size=size)
                        return self.send_json(200,result)
                    data=self.read_json(); optimization.install(db); db.commit(); db.execute('BEGIN IMMEDIATE')
                    kind=data.get('kind'); model_id=data.get('model_id'); run_id=data.get('run_id')
                    if kind not in ('playground','evaluation','chat_load'): raise ValueError('Invalid task type')
                    if kind=='chat_load':
                        worker=db.execute("SELECT details,(julianday('now')-julianday(last_seen))*86400 AS age FROM worker_status WHERE id=1").fetchone()
                        if not worker or worker['age']>=90 or 'resident_chat_v1' not in json.loads(worker['details']).get('capabilities',[]):
                            raise ValueError('The connected worker cannot preload chat models')
                        if jobs.queue_paused(db) or db.execute("SELECT 1 FROM runs WHERE status IN ('queued','preparing','running','cancelling') AND deleted_at IS NULL LIMIT 1").fetchone() or db.execute("SELECT 1 FROM worker_tasks WHERE state IN ('queued','running','cancelling') AND deleted_at IS NULL LIMIT 1").fetchone() or db.execute("SELECT 1 FROM optimization_studies WHERE state='running' AND deleted_at IS NULL LIMIT 1").fetchone():
                            raise ValueError('The worker is busy; the model will load when you send a message')
                        storage_cleanup.install(db)
                        old=[row['id'] for row in db.execute("SELECT id FROM worker_tasks WHERE kind='chat_load' AND state IN ('completed','failed','cancelled','interrupted') AND updated_at < datetime('now','-1 day')")]
                        db.executemany('INSERT OR IGNORE INTO task_cleanup_queue(task_id) VALUES (?)',[(tid,) for tid in old])
                        db.executemany('DELETE FROM worker_tasks WHERE id=?',[(tid,) for tid in old])
                    model=db.execute("SELECT * FROM model_catalog WHERE id=? AND status='verified' AND deleted_at IS NULL",(model_id,)).fetchone()
                    if not model: raise ValueError('Choose a verified model')
                    context=db.execute('SELECT system_prompt,split_policy FROM project_context WHERE project_id=?',(pid,)).fetchone()
                    prompt=data.get('system_prompt',context['system_prompt'] if context else '')
                    if not isinstance(prompt,str) or len(prompt)>50000: raise ValueError('Invalid system prompt')
                    payload={'model':model['model'],'revision':model['revision'],'system_prompt':prompt}
                    if kind in ('playground','chat_load') and data.get('presence_managed') is True:
                        payload['presence_managed']=True
                    if run_id:
                        run=db.execute("SELECT * FROM runs WHERE id=? AND project_id=? AND status='completed' AND deleted_at IS NULL",(run_id,pid)).fetchone()
                        if not run or run['base_model']!=model['model']:
                            raise ValueError('Adapter must belong to the exact base model and revision')
                        attempt=db.execute("SELECT id FROM job_attempts WHERE run_id=? AND state='completed' ORDER BY id DESC LIMIT 1",(run_id,)).fetchone()
                        if not attempt: raise ValueError('Completed adapter is unavailable')
                        revision = json.loads(run['config']).get('model_revision')
                        if not revision:
                            manifest = db.execute("SELECT sha256 FROM job_artifacts WHERE attempt_id=? AND name='manifest.json'", (attempt['id'],)).fetchone()
                            path = Path(db_path).parent / 'artifacts' / str(attempt['id']) / 'manifest.json'
                            if not manifest or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != manifest['sha256']:
                                raise ValueError('The training model revision cannot be verified from the run manifest')
                            metadata = json.loads(path.read_text())
                            if metadata.get('model') != run['base_model']:
                                raise ValueError('Training manifest model does not match the run')
                            revision = metadata.get('model_revision')
                        if revision != model['revision']:
                            raise ValueError('Adapter must belong to the exact base model and revision')
                        for filename in ('adapter/adapter_config.json','adapter/adapter_model.safetensors'):
                            artifact=db.execute('SELECT sha256 FROM job_artifacts WHERE attempt_id=? AND name=?',(attempt['id'],filename)).fetchone()
                            target=Path(db_path).parent / 'artifacts' / str(attempt['id']) / filename
                            if not artifact or not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest()!=artifact['sha256']:
                                raise ValueError('A complete integrity-checked adapter is required')
                        payload['adapter_attempt_id']=attempt['id']
                        payload['adapter_run_id']=run['id']; payload['adapter_name']=run['name']
                        if kind=='evaluation': payload['compare_base']=True
                    if kind=='playground':
                        text=data.get('input')
                        if not isinstance(text,str) or not 1<=len(text.strip())<=50000: raise ValueError('Enter input text')
                        payload['input']=text
                        messages=data.get('messages')
                        if messages is not None:
                            if not isinstance(messages,list) or not 1<=len(messages)<=40 or any(not isinstance(m,dict) or m.get('role') not in ('user','assistant') or not isinstance(m.get('content'),str) or not m['content'].strip() or len(m['content'])>50000 for m in messages) or messages[0]['role']!='user' or messages[-1]['role']!='user' or any(messages[i]['role']==messages[i-1]['role'] for i in range(1,len(messages))) or sum(len(m['content']) for m in messages)>100000:
                                raise ValueError('Invalid conversation history')
                            payload['messages']=[{'role':m['role'],'content':m['content']} for m in messages]
                    elif kind=='evaluation':
                        vid=data.get('version_id'); count=data.get('samples',8)
                        if type(count) is not int or not 1<=count<=100: raise ValueError('Sample count must be 1 to 100')
                        if not db.execute('SELECT 1 FROM versions WHERE id=? AND project_id=? AND deleted_at IS NULL',(vid,pid)).fetchone(): raise ValueError('Choose a dataset version')
                        import random
                        rows=[json.loads(r['snapshot']) for r in db.execute("SELECT snapshot FROM version_examples WHERE version_id=? AND split='valid' ORDER BY example_id",(vid,))]
                        if not rows: raise ValueError('No validation examples in version')
                        payload['examples']=random.Random(42).sample(rows,min(count,len(rows)));payload['version_id']=vid
                    conversation_id=data.get('conversation_id');request_key=data.get('request_key')
                    if conversation_id is not None:
                        if kind!='playground' or type(conversation_id) is not int or not isinstance(request_key,str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,80}',request_key): raise ValueError('Invalid conversation request')
                        conversation=chat.get(db,pid,conversation_id)
                        request_hash=hashlib.sha256(canonical({'input':payload['input'],'model':payload['model'],'revision':payload['revision'],'adapter_run_id':payload.get('adapter_run_id'),'system_prompt':payload['system_prompt'],'regenerate_turn_id':data.get('regenerate_turn_id')}).encode('utf-8')).hexdigest()
                        existing=db.execute('SELECT * FROM chat_turns WHERE conversation_id=? AND request_key=?',(conversation_id,request_key)).fetchone()
                        if existing:
                            if existing['task_id'] is None: raise ValueError('This previous request is no longer available')
                            if existing['request_hash'] and existing['request_hash']!=request_hash:
                                raise ValueError('This request identifier was already used for different content')
                            return self.send_json(200,{'id':existing['task_id'],'turn_id':existing['id'],'state':existing['state'],'conversation_id':conversation_id})
                        if db.execute("SELECT 1 FROM chat_turns c JOIN worker_tasks t ON t.id=c.task_id WHERE c.conversation_id=? AND t.state IN ('queued','running','cancelling')",(conversation_id,)).fetchone(): raise ValueError('Wait for the current response or stop it before sending another')
                        regenerate_of=data.get('regenerate_turn_id')
                        if regenerate_of is not None:
                            if type(regenerate_of) is not int: raise ValueError('Invalid response to regenerate')
                            source=db.execute("SELECT id,input,regenerate_of FROM chat_turns WHERE id=? AND conversation_id=? AND state='completed' AND output IS NOT NULL",(regenerate_of,conversation_id)).fetchone()
                            latest=db.execute("SELECT MAX(id) FROM chat_turns WHERE conversation_id=? AND state='completed' AND output IS NOT NULL",(conversation_id,)).fetchone()[0]
                            if not source or source['id']!=latest or source['input']!=payload['input']: raise ValueError('Only the latest completed response can be regenerated')
                            regenerate_of=source['regenerate_of'] or source['id']
                        history_sql="""SELECT c.input,c.output FROM chat_turns c WHERE c.conversation_id=? AND c.state='completed' AND c.output IS NOT NULL
                            AND c.id=(SELECT MAX(x.id) FROM chat_turns x WHERE x.conversation_id=c.conversation_id AND x.state='completed' AND x.output IS NOT NULL AND COALESCE(x.regenerate_of,x.id)=COALESCE(c.regenerate_of,c.id))"""
                        params=[conversation_id]
                        if regenerate_of is not None:
                            history_sql+=' AND COALESCE(c.regenerate_of,c.id)<?';params.append(regenerate_of)
                        previous=db.execute(history_sql+' ORDER BY COALESCE(c.regenerate_of,c.id)',params).fetchall()
                        history=[]
                        for turn in previous:
                            history.extend([{'role':'user','content':turn['input']},{'role':'assistant','content':turn['output']}])
                        history.append({'role':'user','content':payload['input']})
                        if len(history)>40 or sum(len(m['content']) for m in history)>100000: raise ValueError('This conversation has reached its context limit. Start a new conversation to continue.')
                        payload['messages']=history
                    cur=db.execute('INSERT INTO worker_tasks(id,project_id,kind,payload) VALUES (?,?,?,?)',(tasks.next_task_id(db),pid,kind,canonical(payload)))
                    turn_id=None
                    if conversation_id is not None:
                        turn_id=db.execute('INSERT INTO chat_turns(conversation_id,task_id,request_key,input,model,revision,adapter_run_id,adapter_attempt_id,adapter_name,regenerate_of,request_hash,system_prompt) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(conversation_id,cur.lastrowid,request_key,payload['input'],payload['model'],payload['revision'],payload.get('adapter_run_id'),payload.get('adapter_attempt_id'),payload.get('adapter_name'),regenerate_of,request_hash,payload['system_prompt'])).lastrowid
                        new_title=payload['input'].strip().split('\n',1)[0][:80] or 'New conversation'
                        db.execute("UPDATE chat_conversations SET title=CASE WHEN title='New conversation' THEN ? ELSE title END,system_prompt=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",(new_title,payload['system_prompt'],conversation_id))
                    db.commit()
                    return self.send_json(201,{'id':cur.lastrowid,'turn_id':turn_id,'state':'queued','conversation_id':conversation_id})
                if path.startswith('/api/v1/worker/jobs'):
                    if not worker_auth.authorized(db, self.headers.get('Authorization', '')):
                        return self.send_json(401, {'error': 'Unauthorized'})
                    if not training_enabled:
                        return self.send_json(503, {'error': 'Training is disabled'})
                    jobs.install(db)
                    db.commit()
                    if path == '/api/v1/worker/jobs/claim' and method == 'POST':
                        claim = self.read_json()
                        capabilities = claim.get('capabilities', [])
                        if not isinstance(capabilities, list) or len(capabilities) > 16 or any(not isinstance(c, str) or len(c) > 80 for c in capabilities):
                            raise ValueError('Invalid worker capabilities')
                        result = jobs.claim_next(db, capabilities)
                        db.commit()
                        return self.send_json(200, {'job': result})
                    match_job = re.fullmatch(r'/api/v1/worker/jobs/(\d+)/(update|status|event|artifact|prune)', path)
                    if match_job and method == 'POST':
                        attempt_id, action = int(match_job.group(1)), match_job.group(2)
                        data = self.read_json(MAX_ARTIFACT_BODY if action == 'artifact' else MAX_BODY)
                        if action == 'status':
                            state = jobs.attempt_status(db, attempt_id, data.get('lease'))
                            if 'paused' in data:
                                if type(data['paused']) is not bool: raise ValueError('Invalid pause acknowledgement')
                                db.execute('UPDATE runs SET pause_acknowledged=? WHERE id=(SELECT run_id FROM job_attempts WHERE id=?)', (int(data['paused']), attempt_id))
                            pause = db.execute('SELECT r.pause_requested FROM runs r JOIN job_attempts a ON a.run_id=r.id WHERE a.id=?',(attempt_id,)).fetchone()
                            db.commit()
                            return self.send_json(200, {'state': state, 'pause_requested': bool(pause['pause_requested'])})
                        if action == 'prune':
                            state = jobs.attempt_status(db, attempt_id, data.get('lease'))
                            if state not in ('running', 'cancelling'):
                                raise ValueError('Job is not active')
                            run = db.execute('SELECT r.config FROM runs r JOIN job_attempts a ON a.run_id=r.id WHERE a.id=?', (attempt_id,)).fetchone()
                            config = json.loads(run['config']) if run else {}
                            if config.get('settings_version') != 2 or config.get('checkpoint_policy') != 'best_latest':
                                raise ValueError('Checkpoint pruning is not enabled for this run')
                            keep = data.get('keep')
                            if not isinstance(keep, list) or not 1 <= len(keep) <= 2 or len(set(keep)) != len(keep) or any(not isinstance(k,str) or not re.fullmatch(r'checkpoint-[1-9][0-9]*', k) for k in keep):
                                raise ValueError('Invalid checkpoint retention request')
                            for folder in keep:
                                for filename in ('adapter_config.json', 'adapter_model.safetensors'):
                                    retained_name = f'{folder}/{filename}'
                                    retained = db.execute('SELECT sha256 FROM job_artifacts WHERE attempt_id=? AND name=?', (attempt_id, retained_name)).fetchone()
                                    retained_path = Path(db_path).parent / 'artifacts' / str(attempt_id) / retained_name
                                    if not retained or not retained_path.is_file() or hashlib.sha256(retained_path.read_bytes()).hexdigest() != retained['sha256']:
                                        raise ValueError('Retained checkpoints must be uploaded and verified before pruning')
                            rows = db.execute("SELECT name FROM job_artifacts WHERE attempt_id=? AND name LIKE 'checkpoint-%'", (attempt_id,)).fetchall()
                            remove = [row['name'] for row in rows if re.fullmatch(r'checkpoint-[1-9][0-9]*/(?:adapter_config\.json|adapter_model\.safetensors)', row['name']) and row['name'].split('/',1)[0] not in keep]
                            db.executemany('DELETE FROM job_artifacts WHERE attempt_id=? AND name=?', [(attempt_id,name) for name in remove])
                            db.commit()
                            for name in remove:
                                try:
                                    (Path(db_path).parent / 'artifacts' / str(attempt_id) / name).unlink(missing_ok=True)
                                except OSError:
                                    pass  # A retained orphan is safer than a broken database record.
                            return self.send_json(200, {'ok':True})
                        if action == 'artifact':
                            state = jobs.attempt_status(db, attempt_id, data.get('lease'))
                            if state not in ('running', 'cancelling'):
                                raise ValueError('Job is not active')
                            name = data.get('name')
                            if not isinstance(name, str) or not re.fullmatch(r'(?:adapter|checkpoint-[0-9]+)/(?:adapter_model\.safetensors|adapter_config\.json)|manifest\.json|evaluation\.json', name):
                                raise ValueError('Invalid artifact name')
                            try:
                                content = base64.b64decode(data.get('content', ''), validate=True)
                            except (ValueError, TypeError):
                                raise ValueError('Invalid artifact encoding')
                            if not content or len(content) > MAX_ARTIFACT:
                                raise ValueError('Artifact must be between 1 byte and 16 MiB')
                            sha = hashlib.sha256(content).hexdigest()
                            existing = db.execute('SELECT sha256 FROM job_artifacts WHERE attempt_id=? AND name=?', (attempt_id, name)).fetchone()
                            if existing and existing['sha256'] != sha:
                                raise ValueError('Artifact already exists with different contents')
                            target = Path(db_path).parent / 'artifacts' / str(attempt_id) / name
                            target.parent.mkdir(parents=True, exist_ok=True)
                            if not target.exists():
                                with target.open('xb') as file:
                                    file.write(content)
                            elif hashlib.sha256(target.read_bytes()).hexdigest() != sha:
                                raise ValueError('Existing artifact differs')
                            db.execute('INSERT OR IGNORE INTO job_artifacts (attempt_id,name,sha256,size) VALUES (?,?,?,?)', (attempt_id, name, sha, len(content)))
                        elif action == 'event':
                            if 'events' in data:
                                jobs.append_events(db, attempt_id, data.get('lease'), data['events'])
                            else:
                                jobs.append_event(db, attempt_id, data.get('lease'), data.get('message'), data.get('event_key'))
                            optimization.maybe_prune(db, attempt_id, data.get('events') if 'events' in data else [{'message':data.get('message')}])
                        else:
                            jobs.update_attempt(db, attempt_id, data.get('lease'), data.get('state'), data.get('message', ''))
                        db.commit()
                        return self.send_json(200, {'ok': True})
                    raise LookupError('Not found')
                match_evaluation = re.fullmatch(r'/api/v1/projects/(\d+)/runs/(\d+)/evaluation', path)
                if match_evaluation and method == 'GET':
                    project_id, run_id = match_evaluation.groups()
                    jobs.install(db)
                    artifact = db.execute("SELECT f.* FROM job_artifacts f JOIN job_attempts a ON a.id=f.attempt_id JOIN runs r ON r.id=a.run_id WHERE r.project_id=? AND r.id=? AND f.name='evaluation.json' ORDER BY f.id DESC LIMIT 1", (project_id,run_id)).fetchone()
                    if artifact is None:
                        raise LookupError('Evaluation not available')
                    target = Path(db_path).parent / 'artifacts' / str(artifact['attempt_id']) / 'evaluation.json'
                    if not target.is_file():
                        raise LookupError('Evaluation file not found')
                    content = target.read_bytes()
                    if hashlib.sha256(content).hexdigest() != artifact['sha256']:
                        raise ValueError('Evaluation integrity check failed')
                    return self.send_json(200, json.loads(content))
                match_download = re.fullmatch(r'/api/v1/projects/(\d+)/runs/(\d+)/artifacts/(\d+)', path)
                if match_download and method == 'GET':
                    project_id, run_id, artifact_id = match_download.groups()
                    jobs.install(db)
                    artifact = db.execute('SELECT f.* FROM job_artifacts f JOIN job_attempts a ON a.id=f.attempt_id JOIN runs r ON r.id=a.run_id WHERE r.project_id=? AND r.id=? AND f.id=?', (project_id,run_id,artifact_id)).fetchone()
                    if artifact is None:
                        raise LookupError('Artifact not found')
                    target = Path(db_path).parent / 'artifacts' / str(artifact['attempt_id']) / artifact['name']
                    if not target.is_file():
                        raise LookupError('Artifact file not found')
                    content = target.read_bytes()
                    if hashlib.sha256(content).hexdigest() != artifact['sha256']:
                        raise ValueError('Artifact integrity check failed')
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/octet-stream')
                    self.send_header('Content-Disposition', 'attachment; filename="' + Path(artifact['name']).name + '"')
                    self.send_header('Content-Length', str(len(content)))
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.end_headers()
                    self.wfile.write(content)
                    return
                match_study = re.fullmatch(r'/api/v1/projects/(\d+)/optimizations(?:/(\d+)(?:/(start|cancel|pause|resume|prune-adapters|analysis|importance))?)?', path)
                if match_study:
                    pid, sid, action = match_study.groups()
                    require_project(db, pid); optimization.install(db)
                    if method == 'GET' and not sid:
                        paging=pagination(parse_qs(parsed.query))
                        sql='SELECT id FROM optimization_studies WHERE project_id=? AND deleted_at IS NULL ORDER BY id DESC'; args=[pid]
                        if paging:
                            page,size=paging; total=db.execute('SELECT count(*) FROM optimization_studies WHERE project_id=? AND deleted_at IS NULL',(pid,)).fetchone()[0]
                            sql+=' LIMIT ? OFFSET ?'; args.extend([size,(page-1)*size])
                        rows=db.execute(sql,args).fetchall()
                        summarize=parse_qs(parsed.query).get('summary') == ['1']
                        if summarize: jobs.install(db)
                        render=optimization.list_summary if summarize else optimization.details
                        result={'studies':[render(db,pid,row['id']) for row in rows]}
                        if paging: result.update(total=total,page=page,page_size=size)
                        return self.send_json(200,result)
                    if method == 'GET' and sid and not action:
                        return self.send_json(200, optimization.details(db, pid, sid))
                    if method == 'GET' and sid and action in ('analysis','importance'):
                        return self.send_json(200, optimization.analysis(db,pid,sid,importance=action=='importance'))
                    if method == 'POST' and sid and action:
                        self.read_json()
                        if not training_enabled: return self.send_json(503, {'error': 'Training is disabled'})
                        db.commit(); db.execute('BEGIN IMMEDIATE')
                        if action == 'prune-adapters':
                            result=optimization.prune_adapters(db,pid,sid); db.commit()
                            storage_cleanup.clean_web(db,Path(db_path).parent); db.commit()
                            return self.send_json(200,result)
                        (optimization.set_pause(db,pid,sid,action=='pause') if action in ('pause','resume') else (optimization.start if action == 'start' else optimization.cancel)(db, pid, sid))
                        db.commit(); return self.send_json(200, optimization.details(db, pid, sid))
                    if method == 'DELETE' and sid and not action:
                        db.commit(); db.execute('BEGIN IMMEDIATE')
                        group = optimization.details(db, pid, sid)
                        if group['study']['state'] in ('running','paused') or any(t['status'] in ('queued','preparing','running','cancelling') for t in group['trials']):
                            raise ValueError('Cancel the study and wait for its trial to stop before removing it')
                        jobs.install(db); tasks.install(db)
                        run_ids=[t['id'] for t in group['trials']] + [group['study']['source_run_id']]
                        db.execute('DELETE FROM optimization_trials WHERE study_id=?',(sid,))
                        db.execute('DELETE FROM optimization_studies WHERE id=?',(sid,))
                        storage_cleanup.remove_runs(db,run_ids)
                        db.commit(); storage_cleanup.clean_web(db,Path(db_path).parent); db.commit()
                        return self.send_json(200, {'ok': True})
                    raise LookupError('Not found')
                match_action = re.fullmatch(r'/api/v1/projects/(\d+)/runs/(\d+)/(queue|cancel|rerun|pause|resume)', path)
                if match_action and method == 'POST':
                    if not training_enabled:
                        return self.send_json(503, {'error': 'Training is disabled'})
                    project_id, run_id, action = match_action.groups()
                    self.read_json()
                    jobs.install(db)
                    if action in ('queue','rerun','pause','resume'):
                        db.commit(); db.execute('BEGIN IMMEDIATE')
                    if action == 'rerun':
                        old = db.execute('SELECT * FROM runs WHERE id=? AND project_id=? AND deleted_at IS NULL', (run_id, project_id)).fetchone()
                        if not old: raise LookupError('Run not found')
                        if old['status'] not in ('completed','failed','interrupted','cancelled'):
                            raise ValueError('Only finished runs can be run again')
                        if old['base_model'] != 'HuggingFaceTB/SmolLM2-135M-Instruct' and json.loads(old['config']).get('worker_capability') not in ('dynamic_model_v1','advanced_training_v1','auto_training_v1','auto_sequence_v1','attention_backend_v1','adapter_regularization_v1','checkpoint_validator_v1'):
                            raise ValueError('This model requires a dynamically compatible worker')
                        cur = db.execute("INSERT INTO runs(id,project_id,version_id,name,base_model,config,status) VALUES (?,?,?,?,?,?,'draft')", (jobs.next_run_id(db),project_id,old['version_id'],(old['name'][:112] + ' · retry'),old['base_model'],old['config']))
                        jobs.queue_run(db,project_id,cur.lastrowid)
                        db.commit()
                        return self.send_json(201, {'ok':True, 'run_id':cur.lastrowid})
                    if action == 'queue':
                        run = db.execute('SELECT base_model,config FROM runs WHERE id=? AND project_id=? AND deleted_at IS NULL', (run_id, project_id)).fetchone()
                        if run is None:
                            raise LookupError('Run not found')
                        run_config = json.loads(run['config'])
                        if run['base_model'] != 'HuggingFaceTB/SmolLM2-135M-Instruct' and run_config.get('worker_capability') not in ('dynamic_model_v1','advanced_training_v1','auto_training_v1','auto_sequence_v1','attention_backend_v1','adapter_regularization_v1','checkpoint_validator_v1'):
                            raise ValueError('This model requires a dynamically compatible worker')
                        jobs.queue_run(db, project_id, run_id)
                    elif action in ('pause','resume'):
                        jobs.set_pause(db, project_id, run_id, action == 'pause')
                    else:
                        jobs.cancel_run(db, project_id, run_id)
                    db.commit()
                    return self.send_json(200, {'ok': True})
                if path == '/api/v1/worker/cleanup' and method == 'POST':
                    if not worker_auth.authorized(db, self.headers.get('Authorization', '')):
                        return self.send_json(401, {'error':'Unauthorized'})
                    data=self.read_json(); ids=data.get('attempts',[]); task_ids=data.get('tasks',[])
                    if any(not isinstance(items,list) or len(items)>50 or any(type(x) is not int or x<1 for x in items) for items in (ids,task_ids)):
                        raise ValueError('Invalid cleanup acknowledgement')
                    jobs.install(db)
                    db.executemany('UPDATE run_cleanup_queue SET worker_done=1 WHERE attempt_id=?',[(x,) for x in ids])
                    db.executemany('UPDATE adapter_cleanup_queue SET worker_done=1 WHERE attempt_id=?',[(x,) for x in ids])
                    db.executemany('DELETE FROM task_cleanup_queue WHERE task_id=?',[(x,) for x in task_ids])
                    storage_cleanup.clean_web(db,Path(db_path).parent); db.commit()
                    return self.send_json(200,{'ok':True})
                if path == '/api/v1/worker/heartbeat' and method == 'POST':
                    if not worker_auth.authorized(db, self.headers.get('Authorization', '')):
                        return self.send_json(401, {'error': 'Unauthorized'})
                    data = self.read_json()
                    name = data.get('name')
                    if not isinstance(name, str) or not 1 <= len(name) <= 120:
                        raise ValueError('Invalid worker name')
                    details = data.get('details', {})
                    if not isinstance(details, dict) or len(canonical(details)) > 8192:
                        raise ValueError('Invalid worker details')
                    db.execute('INSERT INTO worker_status (id,name,details,last_seen) VALUES (1,?,?,CURRENT_TIMESTAMP) ON CONFLICT(id) DO UPDATE SET name=excluded.name, details=excluded.details, last_seen=CURRENT_TIMESTAMP', (name, canonical(details)))
                    jobs.install(db); tasks.install(db); storage_cleanup.clean_web(db,Path(db_path).parent); storage_cleanup.compact_old_steps(db)
                    pending=[r['attempt_id'] for r in db.execute('SELECT attempt_id FROM run_cleanup_queue WHERE worker_done=0 UNION SELECT attempt_id FROM adapter_cleanup_queue WHERE worker_done=0 ORDER BY attempt_id LIMIT 50')]
                    db.commit()
                    pending_tasks=[r['task_id'] for r in db.execute('SELECT task_id FROM task_cleanup_queue ORDER BY task_id LIMIT 50')]
                    viewers=db.execute("SELECT count(*) FROM chat_presence WHERE updated_at >= datetime('now','-90 seconds')").fetchone()[0]
                    return self.send_json(200, {'ok': True, 'cleanup_attempts':pending, 'cleanup_tasks':pending_tasks, 'chat_viewers':viewers})
                if path == '/api/v1/queue' and method == 'POST':
                    data = self.read_json()
                    if type(data.get('paused')) is not bool: raise ValueError('Provide a queue pause state')
                    db.commit(); db.execute('BEGIN IMMEDIATE')
                    optimization.install(db)
                    jobs.set_queue_paused(db,data['paused'])
                    db.commit()
                    return self.send_json(200, {'paused': data['paused']})
                if path == '/api/v1/capabilities' and method == 'GET':
                    worker = db.execute("SELECT *, (julianday('now') - julianday(last_seen)) * 86400 AS age FROM worker_status WHERE id=1").fetchone()
                    info = {'queue_paused': jobs.queue_paused(db), 'state': 'online' if worker and worker['age'] < 90 else 'offline', 'name': worker['name'] if worker else None, 'last_seen': worker['last_seen'] if worker else None, 'age_seconds':max(0,round(worker['age'])) if worker and worker['age'] is not None else None, 'details': json.loads(worker['details']) if worker else {}}
                    jobs.install(db); tasks.install(db)
                    active_run = db.execute("SELECT r.id,r.name,r.project_id,r.status,r.config,r.pause_requested,r.pause_acknowledged,p.name AS project_name,(SELECT a.created_at FROM job_attempts a WHERE a.run_id=r.id ORDER BY a.id DESC LIMIT 1) AS started_at,(SELECT a.updated_at FROM job_attempts a WHERE a.run_id=r.id ORDER BY a.id DESC LIMIT 1) AS updated_at FROM runs r JOIN projects p ON p.id=r.project_id WHERE r.status IN ('preparing','running','cancelling') ORDER BY r.id LIMIT 1").fetchone()
                    active_task = db.execute("SELECT t.id,t.kind,t.project_id,t.state,t.progress,t.started_at,t.updated_at,p.name AS project_name,(SELECT c.conversation_id FROM chat_turns c WHERE c.task_id=t.id) AS conversation_id FROM worker_tasks t LEFT JOIN projects p ON p.id=t.project_id WHERE t.state IN ('running','cancelling') AND t.deleted_at IS NULL ORDER BY t.id LIMIT 1").fetchone()
                    info['activity'] = None
                    if active_run:
                        events = db.execute('SELECT e.message FROM job_events e WHERE e.attempt_id=(SELECT id FROM job_attempts WHERE run_id=? ORDER BY id DESC LIMIT 1) ORDER BY e.id DESC LIMIT 100',(active_run['id'],)).fetchall()
                        run_info = dict(active_run); config = json.loads(run_info.pop('config')); run_info['steps'] = config.get('steps', 10)
                        messages = [e['message'] for e in reversed(events)]
                        optimization.install(db)
                        run_info['group'] = activity_progress.group_progress(db, active_run['id'])
                        run_info['current_step'] = activity_progress.latest_step(db, active_run['id'], messages)
                        info['activity'] = {'type':'training', **run_info, 'events':messages}
                    elif active_task:
                        task_info=dict(active_task)
                        try:
                            reported=json.loads(task_info.get('progress') or '{}')
                            if isinstance(reported,dict) and reported.get('event')=='chat_stream': task_info['progress']=canonical({'phase':'generating'})
                        except (TypeError,ValueError): task_info['progress']='{}'
                        info['activity'] = {'type':'task', **task_info}
                    info['queue'] = activity_progress.queued_work(db)
                    info['recent_problem'] = activity_progress.recent_problem(db)
                    return self.send_json(200, {'worker': info, 'training': training_enabled, 'evaluation': bool(training_enabled and info['state'] == 'online' and 'inference_tasks_v1' in info['details'].get('capabilities', [])), 'export': False, 'dataset_export': True, 'vision_training': False})
                group_match = re.fullmatch(r'/api/v1/project-groups(?:/(\d+))?', path)
                if group_match:
                    gid = group_match.group(1)
                    if not gid and method == 'GET':
                        return self.send_json(200, {'groups': [dict(r) for r in db.execute('SELECT * FROM project_groups ORDER BY name COLLATE NOCASE, id')]})
                    if not gid and method == 'POST':
                        data = self.read_json(); name = data.get('name'); description = data.get('description', '')
                        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120 or not isinstance(description, str) or len(description) > 2000:
                            raise ValueError('Provide a project name and a description of at most 2000 characters')
                        cur = db.execute('INSERT INTO project_groups(name,description) VALUES (?,?)', (name.strip(),description.strip()))
                        db.commit()
                        return self.send_json(201, dict(db.execute('SELECT * FROM project_groups WHERE id=?', (cur.lastrowid,)).fetchone()))
                    if gid and method == 'PUT':
                        data = self.read_json(); name = data.get('name'); description = data.get('description', '')
                        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120 or not isinstance(description, str) or len(description) > 2000:
                            raise ValueError('Provide a project name and a description of at most 2000 characters')
                        if not db.execute('UPDATE project_groups SET name=?,description=? WHERE id=?', (name.strip(),description.strip(),gid)).rowcount:
                            raise LookupError('Project not found')
                        db.commit(); return self.send_json(200, dict(db.execute('SELECT * FROM project_groups WHERE id=?',(gid,)).fetchone()))
                    if gid and method == 'DELETE':
                        if db.execute('SELECT 1 FROM projects WHERE group_id=? AND deleted_at IS NULL', (gid,)).fetchone():
                            raise ValueError('Move or remove all subprojects before removing this project')
                        db.execute('UPDATE projects SET group_id=NULL WHERE group_id=?', (gid,))
                        if not db.execute('DELETE FROM project_groups WHERE id=?', (gid,)).rowcount:
                            raise LookupError('Project not found')
                        db.commit(); return self.send_json(200, {'ok':True})
                    raise LookupError('Not found')
                member_match = re.fullmatch(r'/api/v1/projects/(\d+)/group', path)
                if member_match and method == 'PUT':
                    pid = int(member_match.group(1)); require_project(db, pid); gid = self.read_json().get('group_id')
                    if gid is not None and (type(gid) is not int or not db.execute('SELECT 1 FROM project_groups WHERE id=?', (gid,)).fetchone()):
                        raise ValueError('Choose an existing project')
                    db.execute('UPDATE projects SET group_id=? WHERE id=?', (gid,pid)); db.commit()
                    return self.send_json(200, dict(require_project(db,pid)))
                if path == '/api/v1/projects':
                    if method == 'GET':
                        return self.send_json(200, {'projects': [dict(r) for r in db.execute('SELECT * FROM projects WHERE deleted_at IS NULL ORDER BY id DESC')]})
                    if method == 'POST':
                        data = self.read_json(); values = project_data(data); icon = project_icon(data.get('icon', 'cube'))
                        cur = db.execute('INSERT INTO projects (name,description,task_type,icon) VALUES (?,?,?,?)', (*values, icon))
                        db.commit()
                        return self.send_json(201, dict(require_project(db, cur.lastrowid)))
                estimate_match = re.fullmatch(r'/api/v1/projects/(\d+)/training-estimate', path)
                if estimate_match and method == 'GET':
                    pid=int(estimate_match.group(1)); require_project(db,pid); jobs.install(db)
                    query=parse_qs(parsed.query)
                    model=query.get('model',[''])[0]
                    if not model or len(model)>300: raise ValueError('Choose a model')
                    # Matching is optional for older clients; new clients provide
                    # enough provenance to avoid mixing unrelated training runs.
                    version=query.get('version_id',[''])[0]
                    revision=query.get('revision',[''])[0]
                    batch=query.get('batch_size',[''])[0]
                    accumulation=query.get('accumulation',[''])[0]
                    sequence=query.get('sequence',[''])[0]
                    prompt_id=query.get('prompt_id',[''])[0]
                    planned_steps=query.get('planned_steps',[''])[0]
                    if planned_steps and (not planned_steps.isdigit() or not 1<=int(planned_steps)<=10000):
                        raise ValueError('Invalid planned training steps')
                    comparable=all((version,revision,batch,accumulation,sequence))
                    prompt_hash=None
                    if comparable:
                        if not all(v.isdigit() for v in (version,batch,accumulation,sequence)) or not re.fullmatch(r'[0-9a-f]{40}', revision):
                            raise ValueError('Invalid training estimate settings')
                        if not db.execute('SELECT 1 FROM versions WHERE id=? AND project_id=? AND deleted_at IS NULL',(int(version),pid)).fetchone():
                            raise ValueError('Dataset version not found')
                        if prompt_id:
                            if not prompt_id.isdigit(): raise ValueError('Invalid prompt')
                            prompt=db.execute('SELECT content FROM project_prompts WHERE id=? AND project_id=?',(int(prompt_id),pid)).fetchone()
                            if not prompt: raise ValueError('Prompt not found')
                        else:
                            prompt=db.execute('SELECT system_prompt AS content FROM project_context WHERE project_id=?',(pid,)).fetchone()
                        prompt_hash=hashlib.sha256((prompt['content'] if prompt else '').encode()).hexdigest()
                    rates=[]; best=None; study_durations=[]
                    rows=db.execute("""SELECT a.id,a.created_at,a.updated_at,r.id AS run_id,r.version_id,r.config,
                        (julianday(a.updated_at)-julianday(a.created_at))*86400 AS seconds
                        FROM job_attempts a JOIN runs r ON r.id=a.run_id
                        WHERE r.project_id=? AND r.base_model=? AND r.deleted_at IS NULL AND a.state='completed'
                        ORDER BY a.id DESC LIMIT 100""",(pid,model)).fetchall()
                    for row in rows:
                        settings=json.loads(row['config']);steps=settings.get('steps');seconds=row['seconds']
                        if comparable and (row['version_id'] != int(version) or settings.get('model_revision') != revision
                            or settings.get('batch_size') != int(batch) or settings.get('gradient_accumulation_steps') != int(accumulation)
                            or settings.get('max_seq_length') != int(sequence) or settings.get('prompt_sha256') != prompt_hash):
                            continue
                        for event in db.execute("SELECT message FROM job_events WHERE attempt_id=? AND kind='log' AND instr(message, ?) > 0 ORDER BY id DESC LIMIT 1",(row['id'], '"completed_steps"')):
                            try:
                                event_steps=json.loads(event['message']).get('completed_steps')
                                if type(event_steps) is int and event_steps>0: steps=event_steps
                            except (ValueError,TypeError,AttributeError): pass
                        if type(steps) is int and steps>0 and seconds and seconds>0 and len(rates)<10: rates.append(seconds/steps)
                        if comparable:
                            rate=settings.get('learning_rate')
                            scored=optimization.score_info(db,row['run_id'],settings)
                            if type(rate) in (float,int) and 0.000001<=rate<=0.001 and scored and (best is None or scored['loss']<best['validation_loss']):
                                best={'learning_rate':rate,'validation_loss':scored['loss'],'run_id':row['run_id']}
                    # Include completed and genuinely pruned study attempts: they
                    # both consume the study limit, unlike failures and user cancellations.
                    if comparable and planned_steps:
                        optimization.install(db)
                        history=db.execute("""SELECT a.id,a.state,r.version_id,r.config,t.pruned_at_step,
                            (julianday(a.updated_at)-julianday(a.created_at))*86400 AS seconds
                            FROM optimization_trials t JOIN optimization_studies s ON s.id=t.study_id
                            JOIN runs r ON r.id=t.run_id JOIN job_attempts a ON a.id=(SELECT MAX(x.id) FROM job_attempts x WHERE x.run_id=r.id)
                            WHERE s.project_id=? AND s.deleted_at IS NULL AND r.deleted_at IS NULL AND r.base_model=?
                            AND (a.state='completed' OR (a.state='cancelled' AND t.pruned_at_step IS NOT NULL))
                            ORDER BY a.id DESC LIMIT 300""",(pid,model)).fetchall()
                        for row in history:
                            settings=json.loads(row['config']); seconds=row['seconds']
                            past_steps=settings.get('steps'); target_steps=int(planned_steps)
                            if (type(past_steps) is not int or not target_steps/2 <= past_steps <= target_steps*2
                                or row['version_id'] != int(version) or settings.get('model_revision') != revision
                                or settings.get('batch_size') != int(batch) or settings.get('gradient_accumulation_steps') != int(accumulation)
                                or settings.get('max_seq_length') != int(sequence) or settings.get('prompt_sha256') != prompt_hash): continue
                            if seconds and 1 <= seconds <= 604800:
                                study_durations.append((seconds,row['state']=='completed'))
                            if len(study_durations)>=60: break
                    timing = None
                    if len(study_durations)>=3 and any(completed for _,completed in study_durations):
                        timing={'seconds_per_attempt':sum(seconds for seconds,_ in study_durations)/len(study_durations),
                                'attempts':len(study_durations),'completed':sum(completed for _,completed in study_durations),'source':'study'}
                    elif comparable and planned_steps and len(rates)>=3:
                        timing={'seconds_per_attempt':statistics.median(rates)*int(planned_steps),
                                'attempts':len(rates),'completed':len(rates),'source':'step_rate'}
                    return self.send_json(200,{'seconds_per_step':statistics.median(rates) if rates else None,'samples':len(rates),'matched_settings':comparable,'suggestion':best,'study_timing':timing})
                review_match=re.fullmatch(r'/api/v1/projects/(\d+)/examples/review(?:/(\d+))?',path)
                if review_match:
                    pid=int(review_match.group(1)); eid=review_match.group(2); require_project(db,pid)
                    if method=='GET' and not eid:
                        query=parse_qs(parsed.query); category=query.get('filter',['pending'])[0]; after=query.get('after',['0'])[0]
                        if category not in ('pending','approved','rejected','all') or not after.isdigit() or len(after)>18: raise ValueError('Invalid review filter')
                        where='project_id=? AND id>?';params=[pid,int(after)]
                        if category!='all': where+=' AND human_verdict=?';params.append('' if category=='pending' else category)
                        rows=[dict(r) for r in db.execute('SELECT id,input,output,label_origin,review_state,group_key,human_verdict,human_reviewed_at FROM examples WHERE '+where+' ORDER BY id LIMIT 20',params)]
                        counts={'pending':0,'approved':0,'rejected':0}
                        for row in db.execute('SELECT human_verdict,count(*) AS count FROM examples WHERE project_id=? GROUP BY human_verdict',(pid,)):
                            key=row['human_verdict'] or 'pending'
                            if key in counts: counts[key]=row['count']
                        return self.send_json(200,{'examples':rows,'counts':counts})
                    if method=='PUT' and eid:
                        data=self.read_json();verdict=data.get('verdict');expected=data.get('expected')
                        if verdict not in ('','approved','rejected') or not isinstance(expected,dict) or any(not isinstance(expected.get(k),str) for k in ('input','output','label_origin','group_key','human_verdict','review_state')) or (expected.get('human_reviewed_at') is not None and not isinstance(expected.get('human_reviewed_at'),str)):
                            raise ValueError('Invalid review decision')
                        reset_state=data.get('restore_review_state','unreviewed')
                        if reset_state not in ('unreviewed','reviewed','needs-review'): raise ValueError('Invalid review state')
                        state='reviewed' if verdict=='approved' else 'needs-review' if verdict=='rejected' else reset_state
                        db.commit();db.execute('BEGIN IMMEDIATE')
                        cur=db.execute("""UPDATE examples SET human_verdict=?,human_reviewed_at=CASE WHEN ?='' THEN NULL ELSE CURRENT_TIMESTAMP END,review_state=?
                            WHERE id=? AND project_id=? AND input=? AND output=? AND label_origin=? AND group_key=? AND human_verdict=? AND review_state=? AND human_reviewed_at IS ?""",
                            (verdict,verdict,state,int(eid),pid,expected['input'],expected['output'],expected['label_origin'],expected['group_key'],expected['human_verdict'],expected['review_state'],expected.get('human_reviewed_at')))
                        if not cur.rowcount:
                            if db.execute('SELECT 1 FROM examples WHERE id=? AND project_id=?',(eid,pid)).fetchone(): raise ValueError('This example changed. Reload it before reviewing.')
                            raise LookupError('Example not found')
                        row=dict(db.execute('SELECT id,input,output,label_origin,review_state,group_key,human_verdict,human_reviewed_at FROM examples WHERE id=?',(eid,)).fetchone())
                        db.commit();return self.send_json(200,row)
                    raise LookupError('Not found')
                cleanup_match=re.fullmatch(r'/api/v1/projects/(\d+)/examples/cleanup',path)
                if cleanup_match and method=='POST':
                    pid=int(cleanup_match.group(1));require_project(db,pid);data=self.read_json()
                    if type(data.get('preview')) is not bool: raise ValueError('Specify whether this is a preview')
                    if not data['preview']:
                        db.commit();db.execute('BEGIN IMMEDIATE')
                    preview,selection,params=cleanup_selection(db,pid,data)
                    if data['preview']: return self.send_json(200,preview)
                    token=data.get('token')
                    if not isinstance(token,str) or token!=preview['token']: raise ValueError('Examples or snapshots changed since the preview. Review the updated selection and try again.')
                    if not preview['count']: raise ValueError('No examples selected')
                    db.execute('UPDATE example_counter SET value=MAX(value,(SELECT COALESCE(MAX(id),0) FROM examples)) WHERE id=1')
                    db.execute('CREATE TEMP TABLE cleanup_ids (id INTEGER PRIMARY KEY)')
                    db.execute('INSERT INTO cleanup_ids '+selection,params)
                    db.execute('DELETE FROM example_sources WHERE example_id IN (SELECT id FROM cleanup_ids)')
                    deleted=db.execute('DELETE FROM examples WHERE project_id=? AND id IN (SELECT id FROM cleanup_ids)',(pid,)).rowcount
                    db.commit();return self.send_json(200,{'deleted':deleted,'snapshots':preview['snapshots']})
                match = re.fullmatch(r'/api/v1/projects/(\d+)(?:/(examples|imports|versions|runs|context|heldout|prompts|summary)(?:/(\d+))?)?', path)
                if not match:
                    raise LookupError('Not found')
                pid, resource, item_id = match.groups()
                pid = int(pid)
                require_project(db, pid)
                if resource == 'summary' and method == 'GET' and not item_id:
                    metrics, _ = example_metrics(db, pid, include_ids=parse_qs(parsed.query).get('duplicates') == ['1'])
                    metrics['versions'] = db.execute('SELECT count(*) FROM versions WHERE project_id=? AND deleted_at IS NULL', (pid,)).fetchone()[0]
                    metrics['runs'] = db.execute('SELECT count(*) FROM runs WHERE project_id=? AND deleted_at IS NULL', (pid,)).fetchone()[0]
                    metrics['completed_runs'] = db.execute("SELECT count(*) FROM runs WHERE project_id=? AND deleted_at IS NULL AND status='completed'",(pid,)).fetchone()[0]
                    tasks.install(db)
                    metrics['completed_evaluations'] = db.execute("SELECT count(*) FROM worker_tasks WHERE project_id=? AND kind='evaluation' AND state='completed' AND deleted_at IS NULL",(pid,)).fetchone()[0]
                    metrics['empty_fields'] = db.execute("SELECT count(*) FROM examples WHERE project_id=? AND (length(trim(input))=0 OR length(trim(output))=0)",(pid,)).fetchone()[0]
                    metrics['excluded'] = db.execute("SELECT count(*) FROM examples WHERE project_id=? AND human_verdict='rejected'",(pid,)).fetchone()[0]
                    return self.send_json(200, metrics)
                if resource == 'prompts' and not item_id:
                    if method == 'GET':
                        return self.send_json(200, {'prompts': [dict(row) for row in db.execute('SELECT * FROM project_prompts WHERE project_id=? ORDER BY id DESC', (pid,))]})
                    if method == 'POST':
                        data = self.read_json()
                        name, content = data.get('name'), data.get('content')
                        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120 or not isinstance(content, str) or not 1 <= len(content.strip()) <= 50000:
                            raise ValueError('Prompt name and content are required (maximum 50,000 characters)')
                        cur = db.execute('INSERT INTO project_prompts(project_id,name,content,sha256) VALUES (?,?,?,?)', (pid, name.strip(), content, hashlib.sha256(content.encode()).hexdigest()))
                        db.commit()
                        return self.send_json(201, dict(db.execute('SELECT * FROM project_prompts WHERE id=?', (cur.lastrowid,)).fetchone()))
                if resource is None:
                    if method == 'GET':
                        return self.send_json(200, dict(require_project(db, pid)))
                    if method == 'DELETE':
                        jobs.install(db); tasks.install(db); optimization.install(db); db.commit(); db.execute('BEGIN IMMEDIATE')
                        if parse_qs(parsed.query).get('permanent') == ['1']:
                            removed=storage_cleanup.remove_project(db,pid); db.commit()
                            # Bounded batches; remaining files are retried on worker heartbeat.
                            for _ in range((removed['runs']+49)//50+1):
                                before=db.execute('SELECT count(*) FROM run_cleanup_queue WHERE web_done=0').fetchone()[0]
                                if not before: break
                                storage_cleanup.clean_web(db,Path(db_path).parent); db.commit()
                                if db.execute('SELECT count(*) FROM run_cleanup_queue WHERE web_done=0').fetchone()[0]>=before: break
                            return self.send_json(200,{'ok':True,'permanent':True})
                        if db.execute("SELECT 1 FROM runs WHERE project_id=? AND status IN ('queued','preparing','running','cancelling')",(pid,)).fetchone() or db.execute("SELECT 1 FROM worker_tasks WHERE project_id=? AND state IN ('queued','running','cancelling')",(pid,)).fetchone():
                            raise ValueError('Wait for active or queued work to finish before deleting this project')
                        db.execute('UPDATE projects SET deleted_at=CURRENT_TIMESTAMP WHERE id=?',(pid,));db.commit()
                        return self.send_json(200, {'ok':True})
                    if method == 'PUT':
                        data = self.read_json(); values = project_data(data)
                        icon = project_icon(data['icon']) if 'icon' in data else require_project(db,pid)['icon']
                        db.execute('UPDATE projects SET name=?,description=?,task_type=?,icon=? WHERE id=?', (*values, icon, pid))
                        db.commit()
                        return self.send_json(200, dict(require_project(db, pid)))
                if resource == 'context' and method == 'GET' and not item_id:
                    context = db.execute('SELECT * FROM project_context WHERE project_id=?', (pid,)).fetchone()
                    if context is None:
                        return self.send_json(200, {'context': None})
                    return self.send_json(200, {'context': {'details': json.loads(context['details']), 'system_prompt': context['system_prompt'], 'output_schema': json.loads(context['output_schema']), 'training_block_reason': context['training_block_reason'], 'split_policy': context['split_policy']}})
                if resource == 'heldout':
                    if method == 'GET' and not item_id:
                        rows = db.execute('SELECT id,source_id,input,human_output,reviewer,reviewed_at FROM heldout_examples WHERE project_id=? ORDER BY id', (pid,)).fetchall()
                        return self.send_json(200, {'examples': [dict(row) for row in rows]})
                    if method == 'PUT' and item_id:
                        data = self.read_json()
                        reviewer = data.get('reviewer')
                        if data.get('independent') is not True or not isinstance(reviewer, str) or not 1 <= len(reviewer.strip()) <= 120:
                            raise ValueError('Enter a reviewer name and confirm independent human review')
                        row = db.execute('SELECT * FROM heldout_examples WHERE id=? AND project_id=?', (item_id, pid)).fetchone()
                        context = db.execute('SELECT output_schema FROM project_context WHERE project_id=?', (pid,)).fetchone()
                        if row is None or context is None:
                            raise LookupError('Held-out example not found')
                        if row['human_output'] is not None:
                            raise ValueError('This independent label is already saved and cannot be overwritten')
                        result = validate_label(data.get('output'), json.loads(context['output_schema']))
                        changed = db.execute('UPDATE heldout_examples SET human_output=?, reviewer=?, reviewed_at=CURRENT_TIMESTAMP WHERE id=? AND human_output IS NULL', (canonical(result), reviewer.strip(), item_id))
                        if not changed.rowcount:
                            raise ValueError('This independent label was already saved')
                        db.commit()
                        return self.send_json(200, {'ok': True})
                if resource == 'examples':
                    if method == 'GET' and not item_id:
                        query = parse_qs(parsed.query)
                        if 'page' in query:
                            try:
                                page = int(query['page'][0]); size = int(query.get('page_size', ['20'])[0])
                            except (ValueError, IndexError):
                                raise ValueError('Invalid page or page size')
                            if page < 1 or not 1 <= size <= 100:
                                raise ValueError('Invalid page or page size')
                            db.create_function('casefold', 1, lambda value: str(value or '').casefold(), deterministic=True)
                            search = query.get('search', [''])[0].strip()
                            if len(search) > 200: raise ValueError('Search must be at most 200 characters')
                            include_metrics = query.get('include_metrics', ['1'])[0] != '0'
                            metrics, duplicates = example_metrics(db, pid) if include_metrics else (None, None)
                            where = 'e.project_id=?'
                            params = [pid]
                            if search:
                                where += " AND (instr(casefold(e.input),casefold(?))>0 OR instr(casefold(e.output),casefold(?))>0 OR instr(CAST(e.id AS TEXT),?)>0 OR instr(casefold(COALESCE(s.source_id,'')),casefold(?))>0)"
                                params.extend([search]*4)
                            join = ' FROM examples e LEFT JOIN example_sources s ON s.example_id=e.id '
                            working_total = metrics['total'] if metrics is not None else db.execute('SELECT count(*) FROM examples WHERE project_id=?',(pid,)).fetchone()[0]
                            total = db.execute('SELECT count(*)'+join+'WHERE '+where, params).fetchone()[0] if search else working_total
                            rows = db.execute('SELECT e.*,s.source_id,s.original_split,s.source_record'+join+'WHERE '+where+' ORDER BY e.id LIMIT ? OFFSET ?', (*params,size,(page-1)*size))
                            examples = []
                            for record in rows:
                                row = dict(record); source = row.pop('source_record'); source_id = row.pop('source_id'); split = row.pop('original_split')
                                row['duplicate_input'] = row['input'].strip() in duplicates if duplicates is not None else None
                                if source_id is not None:
                                    original = json.loads(source)
                                    row['source'] = {'id':source_id,'split':split,'content_hash':original.get('content_hash'),'group_id':original.get('group_id'),'label_provenance':original.get('label_provenance') if original.get('derived_label_origin','model-assisted') == 'model-assisted' else None,'derivation':original.get('derivation'),'provenance':original.get('provenance')}
                                examples.append(row)
                            result = {'examples':examples,'total':total,'working_total':working_total,'page':page,'page_size':size}
                            if metrics is not None: result['metrics'] = metrics
                            return self.send_json(200, result)
                        rows = [dict(r) for r in db.execute('SELECT * FROM examples WHERE project_id=? ORDER BY id', (pid,))]
                        counts = {}
                        for row in rows:
                            key = row['input'].strip()
                            counts[key] = counts.get(key, 0) + 1
                        sources = {r['example_id']: r for r in db.execute('SELECT s.* FROM example_sources s JOIN examples e ON e.id=s.example_id WHERE e.project_id=?', (pid,))}
                        for row in rows:
                            row['duplicate_input'] = counts[row['input'].strip()] > 1
                            source = sources.get(row['id'])
                            if source:
                                original = json.loads(source['source_record'])
                                row['source'] = {'id': source['source_id'], 'split': source['original_split'], 'content_hash': original.get('content_hash'), 'group_id': original.get('group_id'), 'label_provenance': original.get('label_provenance') if original.get('derived_label_origin', 'model-assisted') == 'model-assisted' else None, 'derivation': original.get('derivation'), 'provenance': original.get('provenance')}
                        return self.send_json(200, {'examples': rows})
                    if method == 'POST' and not item_id:
                        values = example_data(self.read_json())
                        cur = db.execute('INSERT INTO examples (id,project_id,input,output,label_origin,review_state,group_key) VALUES (?,?,?,?,?,?,?)', (next_example_id(db),pid,*values))
                        db.commit()
                        return self.send_json(201, dict(db.execute('SELECT * FROM examples WHERE id=?', (cur.lastrowid,)).fetchone()))
                    if method == 'DELETE' and item_id:
                        data=self.read_json(); expected=data.get('expected')
                        fields=('input','output','label_origin','review_state','group_key','human_verdict','human_reviewed_at')
                        if not isinstance(expected,dict) or any(not isinstance(expected.get(k),str) for k in fields[:-1]) or (expected.get('human_reviewed_at') is not None and not isinstance(expected.get('human_reviewed_at'),str)):
                            raise ValueError('Invalid example revision')
                        db.commit();db.execute('BEGIN IMMEDIATE')
                        current=db.execute('SELECT * FROM examples WHERE id=? AND project_id=?',(item_id,pid)).fetchone()
                        if not current: raise LookupError('Example not found')
                        if any(current[k]!=expected.get(k) for k in fields): raise ValueError('This example changed. Refresh it before removing it.')
                        db.execute('UPDATE example_counter SET value=MAX(value,?) WHERE id=1',(item_id,))
                        db.execute('DELETE FROM example_sources WHERE example_id=?',(item_id,))
                        db.execute('DELETE FROM examples WHERE id=? AND project_id=?',(item_id,pid));db.commit()
                        return self.send_json(200,{'ok':True})
                    if method == 'PUT' and item_id:
                        data = self.read_json()
                        values = example_data(data)
                        expected = data.get('expected')
                        if expected is not None and (not isinstance(expected, dict) or not isinstance(expected.get('input'), str) or not isinstance(expected.get('output'), str) or any(not isinstance(expected.get(k), str) for k in ('label_origin','review_state','group_key'))):
                            raise ValueError('Invalid example revision')
                        source_row = db.execute('SELECT source_record FROM example_sources WHERE example_id=?', (item_id,)).fetchone()
                        if source_row:
                            original = json.loads(source_row['source_record'])
                            if 'group_id' in original:
                                values = (values[0], values[1], original.get('derived_label_origin', 'model-assisted'), values[3], original['group_id'])
                        condition = ' AND input=? AND output=? AND label_origin=? AND review_state=? AND group_key=?' if expected is not None else ''
                        inp,out,origin,review,group=values
                        params = (inp,out,origin,inp,out,review,group,inp,out,inp,out,item_id,pid,*(tuple(expected[k] for k in ('input','output','label_origin','review_state','group_key')) if expected is not None else ()))
                        cur = db.execute("""UPDATE examples SET input=?,output=?,label_origin=?,
                            review_state=CASE WHEN human_verdict='rejected' THEN 'needs-review' WHEN human_verdict='approved' AND (input<>? OR output<>?) THEN 'unreviewed' ELSE ? END,
                            group_key=?,human_verdict=CASE WHEN human_verdict='approved' AND (input<>? OR output<>?) THEN '' ELSE human_verdict END,
                            human_reviewed_at=CASE WHEN human_verdict='approved' AND (input<>? OR output<>?) THEN NULL ELSE human_reviewed_at END
                            WHERE id=? AND project_id=?""" + condition, params)
                        if not cur.rowcount:
                            if expected is not None and db.execute('SELECT 1 FROM examples WHERE id=? AND project_id=?', (item_id,pid)).fetchone():
                                raise ValueError('This example changed. Refresh it before saving your edit.')
                            raise LookupError('Example not found')
                        db.commit()
                        return self.send_json(200, dict(db.execute('SELECT * FROM examples WHERE id=?', (item_id,)).fetchone()))
                if resource == 'imports' and not item_id:
                    if method == 'POST':
                        data=self.read_json()
                        if data.get('preview') is not True:
                            db.commit(); db.execute('BEGIN IMMEDIATE')
                        result=import_examples(db,pid,data)
                        db.commit()
                        return self.send_json(200 if data.get('preview') is True else 201,result)
                    if method == 'GET':
                        return self.send_json(200, {'imports': [dict(r) for r in db.execute('SELECT i.id,i.filename,i.sha256,i.created_at,(SELECT count(*) FROM examples e WHERE e.project_id=i.project_id AND e.import_id=i.id) AS working_count FROM imports i WHERE i.project_id=? ORDER BY i.id DESC', (pid,))]})
                if resource == 'versions':
                    if method == 'DELETE' and item_id:
                        db.commit(); db.execute('BEGIN IMMEDIATE')
                        if not db.execute('SELECT 1 FROM versions WHERE id=? AND project_id=? AND deleted_at IS NULL', (item_id,pid)).fetchone():
                            raise LookupError('Dataset version not found')
                        if db.execute("SELECT 1 FROM runs WHERE version_id=? AND project_id=? AND status IN ('queued','preparing','running','cancelling')", (item_id,pid)).fetchone():
                            raise ValueError('Wait for queued or active runs using this snapshot to finish')
                        db.execute('UPDATE versions SET deleted_at=CURRENT_TIMESTAMP WHERE id=? AND project_id=?', (item_id,pid)); db.commit()
                        return self.send_json(200, {'ok':True})
                    if method == 'GET' and not item_id:
                        rows = db.execute("SELECT v.*, (SELECT COUNT(*) FROM version_examples e WHERE e.version_id=v.id AND e.split='train') AS train_count FROM versions v WHERE v.project_id=? AND v.deleted_at IS NULL ORDER BY v.id DESC", (pid,))
                        return self.send_json(200, {'versions': [dict(r) for r in rows]})
                    if method == 'POST' and not item_id:
                        vid = create_version(db, pid, self.read_json())
                        db.commit()
                        return self.send_json(201, dict(db.execute('SELECT * FROM versions WHERE id=?', (vid,)).fetchone()))
                    if method == 'GET' and item_id:
                        version = db.execute('SELECT * FROM versions WHERE project_id=? AND id=?', (pid, item_id)).fetchone()
                        if version is None:
                            raise LookupError('Version not found')
                        rows = db.execute('SELECT example_id,split,snapshot FROM version_examples WHERE version_id=? ORDER BY example_id', (item_id,))
                        return self.send_json(200, {'version': dict(version), 'examples': [{'example': json.loads(r['snapshot']), 'split': r['split']} for r in rows]})
                if resource == 'runs' and item_id and method == 'GET':
                    run = db.execute('SELECT * FROM runs WHERE id=? AND project_id=? AND deleted_at IS NULL', (item_id, pid)).fetchone()
                    if run is None:
                        raise LookupError('Run not found')
                    jobs.install(db)
                    if parse_qs(parsed.query).get('summary') == ['1']:
                        return self.send_json(200,{'summary':run_card_summary(db,item_id)})
                    events = db.execute('SELECT e.id,e.attempt_id,e.kind,e.message,e.created_at FROM job_events e JOIN job_attempts a ON a.id=e.attempt_id WHERE a.run_id=? ORDER BY e.id DESC LIMIT 200', (item_id,)).fetchall()
                    artifacts = db.execute('SELECT f.id,f.attempt_id,f.name,f.size,f.sha256 FROM job_artifacts f JOIN job_attempts a ON a.id=f.attempt_id WHERE a.run_id=? ORDER BY f.id', (item_id,)).fetchall()
                    graph_events=[]
                    try: run_config=json.loads(run['config'])
                    except (ValueError,TypeError): run_config={}
                    if isinstance(run_config,dict) and run_config.get('checkpoint_validation'):
                        graph_events=db.execute("SELECT e.id,e.attempt_id,e.kind,e.message,e.created_at FROM job_events e JOIN job_attempts a ON a.id=e.attempt_id WHERE a.run_id=? AND e.kind='log' AND instr(e.message,'\"validator_checkpoint\"')>0 ORDER BY e.id DESC LIMIT 200",(item_id,)).fetchall()
                    optimization.install(db)
                    attempt=db.execute('SELECT id,state,error FROM job_attempts WHERE run_id=? ORDER BY id DESC LIMIT 1',(item_id,)).fetchone()
                    completed=db.execute("SELECT id FROM job_attempts WHERE run_id=? AND state='completed' ORDER BY id DESC LIMIT 1",(item_id,)).fetchone()
                    version=db.execute('SELECT name FROM versions WHERE id=? AND project_id=?',(run['version_id'],pid)).fetchone()
                    trial=db.execute('SELECT number,pruned_at_step FROM optimization_trials WHERE run_id=?',(item_id,)).fetchone()
                    attempt_id=attempt['id'] if attempt else None
                    truncated=bool(attempt_id and db.execute('SELECT 1 FROM job_events WHERE attempt_id=? ORDER BY id DESC LIMIT 1 OFFSET 200',(attempt_id,)).fetchone())
                    checkpoint=db.execute("SELECT message FROM job_events WHERE attempt_id=? AND kind='log' AND instr(message, '\"checkpoint\"')>0 ORDER BY id DESC LIMIT 1",(attempt_id,)).fetchone() if attempt_id else None
                    try: best=json.loads(checkpoint['message']) if checkpoint else {}
                    except (TypeError,ValueError): best={}
                    retained_id=completed['id'] if completed else None
                    names={row['name'] for row in artifacts if row['attempt_id']==retained_id}
                    adapter_available=run['status']=='completed' and {'adapter/adapter_config.json','adapter/adapter_model.safetensors'}.issubset(names)
                    selected=None
                    if adapter_available and 'manifest.json' in names:
                        try:
                            path=Path(db_path).parent / 'artifacts' / str(retained_id) / 'manifest.json'
                            if path.stat().st_size<=1048576:
                                value=json.loads(path.read_text()).get('selected_checkpoint')
                                if type(value) is int and value>=0: selected=value
                        except (OSError,ValueError,AttributeError): pass
                    overview={'attempt_id':attempt_id,'attempt_error':attempt['error'] if attempt else '', 'dataset_name':version['name'] if version else None,
                              'trial_number':trial['number'] if trial else None,'pruned_at_step':trial['pruned_at_step'] if trial else None,
                              'events_truncated':truncated,'adapter_available':adapter_available,'adapter_attempt_id':retained_id if adapter_available else None,
                              'selected_checkpoint':selected,'best_step':best.get('best_step'),'best_validation_loss':best.get('best_validation_loss')}
                    return self.send_json(200, {'run': dict(run), 'events': [dict(row) for row in reversed(events)], 'validator_events':[dict(row) for row in reversed(graph_events)], 'artifacts': [dict(row) for row in artifacts], 'overview':overview})
                if resource == 'runs' and item_id and method == 'DELETE':
                    jobs.install(db); tasks.install(db); optimization.install(db)
                    db.commit();db.execute('BEGIN IMMEDIATE')
                    run=db.execute('SELECT status FROM runs WHERE id=? AND project_id=? AND deleted_at IS NULL',(item_id,pid)).fetchone()
                    if not run: raise LookupError('Run not found')
                    storage_cleanup.remove_runs(db,[item_id]); db.commit()
                    storage_cleanup.clean_web(db,Path(db_path).parent); db.commit()
                    return self.send_json(200,{'ok':True})
                if resource == 'runs' and not item_id:
                    if method == 'GET':
                        optimization.install(db); jobs.install(db)
                        query=parse_qs(parsed.query); paging=pagination(query)
                        if query.get('choices') == ['adapters']:
                            rows=db.execute("""SELECT r.id,r.name,r.base_model,r.status,1 AS adapter_available FROM runs r
                                WHERE r.project_id=? AND r.deleted_at IS NULL AND r.status='completed' AND EXISTS(
                                  SELECT 1 FROM job_attempts a WHERE a.id=(SELECT MAX(a2.id) FROM job_attempts a2 WHERE a2.run_id=r.id AND a2.state='completed')
                                    AND EXISTS(SELECT 1 FROM job_artifacts f WHERE f.attempt_id=a.id AND f.name='adapter/adapter_config.json')
                                    AND EXISTS(SELECT 1 FROM job_artifacts f WHERE f.attempt_id=a.id AND f.name='adapter/adapter_model.safetensors'))
                                ORDER BY r.id DESC""",(pid,))
                            return self.send_json(200,{'runs':[dict(row) for row in rows]})
                        standalone=query.get('standalone') == ['1']
                        compact=query.get('compact') == ['1']
                        where="r.project_id=? AND r.deleted_at IS NULL" + (" AND NOT EXISTS (SELECT 1 FROM optimization_trials ot JOIN optimization_studies os ON os.id=ot.study_id WHERE ot.run_id=r.id AND os.deleted_at IS NULL)" if standalone else "")
                        total=db.execute('SELECT count(*) FROM runs r WHERE '+where,(pid,)).fetchone()[0] if paging else None
                        fields="r.*" if not compact else "r.id,r.project_id,r.version_id,r.name,r.base_model,r.status,r.created_at,r.pause_requested,r.pause_acknowledged,json_object('steps',json_extract(r.config,'$.steps'),'lora_rank',json_extract(r.config,'$.lora_rank'),'max_seq_length',json_extract(r.config,'$.max_seq_length')) AS config"
                        sql="SELECT "+fields+""", (SELECT ot.study_id FROM optimization_trials ot JOIN optimization_studies os ON os.id=ot.study_id WHERE ot.run_id=r.id AND os.deleted_at IS NULL LIMIT 1) AS optimization_id,
                            EXISTS(SELECT 1 FROM job_attempts a WHERE a.id=(SELECT MAX(a2.id) FROM job_attempts a2 WHERE a2.run_id=r.id AND a2.state='completed') AND
                                EXISTS(SELECT 1 FROM job_artifacts f WHERE f.attempt_id=a.id AND f.name='adapter/adapter_config.json') AND
                                EXISTS(SELECT 1 FROM job_artifacts f WHERE f.attempt_id=a.id AND f.name='adapter/adapter_model.safetensors')) AS adapter_available
                            FROM runs r WHERE """+where+" ORDER BY r.id DESC"
                        args=[pid]
                        if paging:
                            page,size=paging; sql+=' LIMIT ? OFFSET ?'; args.extend([size,(page-1)*size])
                        rows=db.execute(sql,args)
                        result={'runs':[dict(r) for r in rows]}
                        if paging: result.update(total=total,page=page,page_size=size)
                        return self.send_json(200,result)
                    if method == 'POST':
                        data = self.read_json()
                        jobs.install(db)
                        db.commit(); db.execute('BEGIN IMMEDIATE')
                        name, model, vid = data.get('name'), data.get('base_model'), data.get('version_id')
                        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120 or not isinstance(model, str) or not 1 <= len(model.strip()) <= 300:
                            raise ValueError('Run name and base model are required')
                        version = db.execute('SELECT * FROM versions WHERE id=? AND project_id=? AND deleted_at IS NULL', (vid, pid)).fetchone()
                        if version is None:
                            raise ValueError('Choose a dataset version in this project')
                        config = data.get('config', {})
                        if not isinstance(config, dict):
                            raise ValueError('Configuration must be an object')
                        model_id = data.get('model_id')
                        selected_model = None
                        if model_id is not None:
                            selected_model = db.execute("SELECT * FROM model_catalog WHERE id=? AND status='verified' AND deleted_at IS NULL", (model_id,)).fetchone()
                            if not selected_model or selected_model['model'] != model:
                                raise ValueError('Choose an available verified model and revision')
                        source_id = data.get('source_run_id')
                        source = None
                        if source_id is not None:
                            if type(source_id) is not int: raise ValueError('Invalid source run')
                            source = db.execute('SELECT * FROM runs WHERE id=? AND project_id=? AND deleted_at IS NULL', (source_id,pid)).fetchone()
                            if not source or source['status'] not in ('completed','failed','interrupted','cancelled'):
                                raise ValueError('Choose a finished run as the source')
                        use_source_prompt = config.get('use_source_prompt', False)
                        if type(use_source_prompt) is not bool or (use_source_prompt and not source):
                            raise ValueError('Original prompt requires a finished source run')
                        context = db.execute('SELECT system_prompt,split_policy FROM project_context WHERE project_id=?', (pid,)).fetchone()
                        prompt_id = config.get('prompt_id')
                        selected_prompt = None
                        if prompt_id is not None:
                            if type(prompt_id) is not int:
                                raise ValueError('Invalid system prompt')
                            selected_prompt = db.execute('SELECT * FROM project_prompts WHERE id=? AND project_id=?', (prompt_id, pid)).fetchone()
                            if not selected_prompt:
                                raise ValueError('System prompt not found in this project')
                        steps = config.get('steps', 10)
                        rank = config.get('lora_rank', 8)
                        rate = config.get('learning_rate', 0.0001)
                        sequence = config.get('max_seq_length', 512)
                        seed = config.get('seed', 42)
                        if type(steps) is not int or not 1 <= steps <= 10000 or type(rank) is not int or not (1 <= rank <= 64 if config.get('settings_version') == 2 else rank in (2, 4, 8)) or type(sequence) is not int or sequence not in (512, 1024, 2048, 3072) or type(seed) is not int or not 0 <= seed <= 2**31-1:
                            raise ValueError('Invalid training steps, LoRA rank, sequence length or seed')
                        if type(rate) not in (int, float) or not 0.000001 <= rate <= 0.001:
                            raise ValueError('Learning rate must be between 0.000001 and 0.001')
                        prompt = selected_prompt['content'] if selected_prompt else (context['system_prompt'] if context else '')
                        config = {'steps':steps, 'lora_rank':rank, 'lora_alpha':2*rank, 'learning_rate':rate, 'max_seq_length':sequence, 'seed':seed, 'model_revision':'12fd25f77366fa6b3b4b768ec3050bf629380bac', 'system_prompt':prompt, 'prompt_id':prompt_id, 'prompt_name':selected_prompt['name'] if selected_prompt else 'Project default', 'prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(), 'dataset_sha256':version['sha256']}
                        train_count = db.execute("SELECT count(*) FROM version_examples WHERE version_id=? AND split='train'", (vid,)).fetchone()[0]
                        advanced = advanced_options(data.get('config', {}), train_count)
                        if advanced:
                            config.update(advanced)
                            config['worker_capability'] = 'auto_training_v1' if advanced['auto_batch_size'] or advanced['early_stopping_patience'] else 'advanced_training_v1'
                        if source:
                            original = json.loads(source['config'])
                            for key in ('batch_size','gradient_checkpointing','lora_dropout','precision','max_new_tokens','trainer','worker','prompt_format'):
                                if key in original and key not in config:
                                    config[key] = original[key]
                            if 'lora_alpha' in original and not advanced:
                                config['lora_alpha'] = 2 * config['lora_rank']
                            if 'dataset_sha256' in original:
                                config['dataset_sha256'] = version['sha256']
                            config['source_run_id'] = source['id']
                        if use_source_prompt:
                            original = json.loads(source['config'])
                            original_prompt = original.get('system_prompt', '')
                            if not isinstance(original_prompt, str): raise ValueError('Original run prompt is unavailable')
                            config.update(system_prompt=original_prompt, prompt_id=original.get('prompt_id'),
                                          prompt_name=original.get('prompt_name', 'Original run'),
                                          prompt_sha256=hashlib.sha256(original_prompt.encode()).hexdigest())
                            if original.get('prompt_format'): config['prompt_format'] = original['prompt_format']
                        if selected_model:
                            config['model_revision'] = selected_model['revision']
                            config['worker_capability'] = ('auto_training_v1' if advanced and (advanced['auto_batch_size'] or advanced['early_stopping_patience']) else 'advanced_training_v1') if advanced else 'dynamic_model_v1'
                        if advanced and advanced['auto_sequence_length']:
                            config['worker_capability'] = 'auto_sequence_v1'
                        limit_row = db.execute("SELECT value FROM app_settings WHERE key='max_sequence_length'").fetchone()
                        if limit_row and config.get('max_seq_length',512) > int(limit_row['value']):
                            raise ValueError('Sequence length exceeds the workspace GPU limit in settings')
                        if advanced and advanced['attention_implementation'] != 'sdpa':
                            config['worker_capability'] = 'attention_backend_v1'
                        optimization_data = data.get('optimization')
                        search_space=optimization_data.get('space',{}) if isinstance(optimization_data,dict) else {}
                        if advanced and (advanced['l1_regularization'] > 0 or advanced['l2_regularization'] > 0 or (isinstance(search_space,dict) and ('l1_regularization' in search_space or 'l2_regularization' in search_space))):
                            config['worker_capability'] = 'adapter_regularization_v1'
                        checkpoint_check=data.get('config',{}).get('checkpoint_validation')
                        if checkpoint_check is not None:
                            if not isinstance(checkpoint_check,dict) or set(checkpoint_check)!={'samples','every'}: raise ValueError('Invalid checkpoint validator settings')
                            samples,every=checkpoint_check['samples'],checkpoint_check['every']
                            if type(samples) is not int or not 1<=samples<=8 or type(every) is not int or not 1<=every<=20: raise ValueError('Choose 1–8 validation examples and a checkpoint interval from 1–20')
                            if not advanced: raise ValueError('Checkpoint graph checks require advanced training')
                            tasks.install(db)
                            stored=db.execute('SELECT definition,revision FROM project_validator WHERE project_id=?',(pid,)).fetchone()
                            if not stored: raise ValueError('Save a project validator before enabling checkpoint checks')
                            graph=validators.validate_definition(json.loads(stored['definition']))
                            if graph.get('graph')!=1 or sum(step['kind']=='result' for step in graph['steps'])!=1: raise ValueError('The project validator needs a connected Validation result node')
                            config['checkpoint_validation']={'definition':graph,'revision':stored['revision'],'sha256':hashlib.sha256(canonical(graph).encode()).hexdigest(),'samples':samples,'every':every}
                            config['worker_capability']='checkpoint_validator_v1'
                        if data.get('sweep_grid') is not None:
                            raise ValueError('Parameter sweeps are no longer supported; use Auto train')
                        cur = db.execute('INSERT INTO runs (id,project_id,version_id,name,base_model,config,status) VALUES (?,?,?,?,?,?,?)', (jobs.next_run_id(db), pid, vid, name.strip(), model.strip(), canonical(config), 'draft'))
                        if optimization_data is not None:
                            sid = optimization.create(db, pid, cur.lastrowid, name.strip(), optimization_data)
                            db.execute('UPDATE runs SET deleted_at=CURRENT_TIMESTAMP WHERE id=?', (cur.lastrowid,))
                            result = optimization.details(db, pid, sid); db.commit()
                            return self.send_json(201, result)
                        db.commit()
                        return self.send_json(201, dict(db.execute('SELECT * FROM runs WHERE id=?', (cur.lastrowid,)).fetchone()))
                raise LookupError('Not found')

        def handle_method(self, method):
            try:
                self.route(method)
            except PermissionError:
                self.send_json(403, {'error': 'Invalid job authorization'})
            except LookupError as exc:
                self.send_json(404, {'error': str(exc)})
            except (ValueError, TypeError) as exc:
                self.send_json(400, {'error': str(exc)})

        def do_GET(self): self.handle_method('GET')
        def do_POST(self): self.handle_method('POST')
        def do_PUT(self): self.handle_method('PUT')
        def do_DELETE(self): self.handle_method('DELETE')

    return Handler


def main():
    db_path = Path(os.environ.get('LLM_TRON_DATA_DIR', Path.home() / '.local/share/llm-tron')) / 'llm-tron.sqlite3'
    with database(db_path) as db:
        jobs.install(db); tasks.install(db); optimization.install(db)
    host = os.environ.get('LLM_TRON_HOST', '127.0.0.1')
    port = int(os.environ.get('LLM_TRON_PORT', '8765'))
    print(f'LLM-Tron listening on http://{host}:{port} (data: {db_path})', flush=True)
    ThreadingHTTPServer((host, port), handler_for(db_path)).serve_forever()


if __name__ == '__main__':
    main()
