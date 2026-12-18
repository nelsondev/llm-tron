"""Persistent worker tasks for model checks, playground and evaluations."""
import json
import secrets
from .store import canonical, digest


def install(db):
    db.execute('''CREATE TABLE IF NOT EXISTS model_catalog (id INTEGER PRIMARY KEY, model TEXT NOT NULL, revision TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', detail TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(model,revision))''')
    if 'deleted_at' not in {r['name'] for r in db.execute('PRAGMA table_info(model_catalog)')}:
        db.execute('ALTER TABLE model_catalog ADD COLUMN deleted_at TEXT')
    db.execute('''CREATE TABLE IF NOT EXISTS worker_tasks (id INTEGER PRIMARY KEY, project_id INTEGER, kind TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued', lease_hash TEXT, result TEXT, error TEXT NOT NULL DEFAULT '', started_at TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    db.execute('''CREATE TABLE IF NOT EXISTS validator_chains (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE, name TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    db.execute('''CREATE TABLE IF NOT EXISTS validator_chain_versions (chain_id INTEGER NOT NULL REFERENCES validator_chains(id) ON DELETE CASCADE, version INTEGER NOT NULL, definition TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(chain_id,version))''')
    db.execute('''CREATE TABLE IF NOT EXISTS validator_library (id INTEGER PRIMARY KEY, name TEXT NOT NULL, definition TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    db.execute('''CREATE TABLE IF NOT EXISTS project_validator (project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE, definition TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    db.execute('''CREATE TABLE IF NOT EXISTS model_exports (task_id INTEGER PRIMARY KEY REFERENCES worker_tasks(id) ON DELETE CASCADE, size INTEGER NOT NULL, sha256 TEXT NOT NULL, complete INTEGER NOT NULL DEFAULT 0)''')
    db.execute('''CREATE TABLE IF NOT EXISTS validator_analyses (id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES worker_tasks(id) ON DELETE CASCADE, name TEXT NOT NULL, definition TEXT NOT NULL, results TEXT NOT NULL, result_hash TEXT NOT NULL, engine_version TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    db.execute('''CREATE TABLE IF NOT EXISTS evaluation_judgments (task_id INTEGER NOT NULL REFERENCES worker_tasks(id) ON DELETE CASCADE, example_id INTEGER NOT NULL, choice TEXT NOT NULL, result_hash TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(task_id,example_id))''')
    db.execute('CREATE INDEX IF NOT EXISTS worker_tasks_project_kind_order ON worker_tasks(project_id,kind,id DESC)')
    db.execute('CREATE TABLE IF NOT EXISTS task_counter (id INTEGER PRIMARY KEY CHECK(id=1), value INTEGER NOT NULL)')
    if not db.execute('SELECT 1 FROM task_counter WHERE id=1').fetchone():
        db.execute('INSERT OR IGNORE INTO task_counter(id,value) SELECT 1,COALESCE(MAX(id),0) FROM worker_tasks')
    if 'progress' not in {r['name'] for r in db.execute('PRAGMA table_info(worker_tasks)')}:
        db.execute("ALTER TABLE worker_tasks ADD COLUMN progress TEXT NOT NULL DEFAULT '{}'")
    if 'deleted_at' not in {r['name'] for r in db.execute('PRAGMA table_info(worker_tasks)')}:
        db.execute('ALTER TABLE worker_tasks ADD COLUMN deleted_at TEXT')
    if 'started_at' not in {r['name'] for r in db.execute('PRAGMA table_info(worker_tasks)')}:
        db.execute('ALTER TABLE worker_tasks ADD COLUMN started_at TEXT')
    db.execute("CREATE INDEX IF NOT EXISTS worker_tasks_queue_order ON worker_tasks(state,id) WHERE deleted_at IS NULL")
    from . import chat
    chat.install(db)


def next_task_id(db):
    db.execute('UPDATE task_counter SET value=MAX(value,(SELECT COALESCE(MAX(id),0) FROM worker_tasks))+1 WHERE id=1')
    return db.execute('SELECT value FROM task_counter WHERE id=1').fetchone()[0]


def claim(db, capabilities=None):
    db.execute('BEGIN IMMEDIATE')
    stale=db.execute("SELECT id,kind,payload FROM worker_tasks WHERE state IN ('running','cancelling') AND updated_at < datetime('now','-5 minutes')").fetchall()
    for row in stale:
        if row['kind']=='model_export':
            from . import storage_cleanup
            storage_cleanup.install(db);db.execute('INSERT OR IGNORE INTO export_cleanup_queue(task_id) VALUES (?)',(row['id'],))
        if row['kind']=='model_check':
            db.execute("UPDATE model_catalog SET status='failed',detail='Worker lease expired' WHERE id=?",(json.loads(row['payload'])['catalog_id'],))
    db.execute("UPDATE worker_tasks SET state='interrupted', error='Worker lease expired', updated_at=CURRENT_TIMESTAMP WHERE state IN ('running','cancelling') AND updated_at < datetime('now','-5 minutes')")
    if db.execute("SELECT 1 FROM worker_tasks WHERE state IN ('running','cancelling')").fetchone() or db.execute("SELECT 1 FROM job_attempts WHERE state IN ('preparing','running','cancelling')").fetchone():
        return None
    from . import jobs
    if jobs.queue_paused(db): return None
    capabilities = capabilities or []
    row = next((item for item in db.execute("SELECT * FROM worker_tasks WHERE state='queued' AND deleted_at IS NULL ORDER BY id")
                if (item['kind']!='model_export' or 'merged_export_v1' in capabilities) and (item['kind']!='chat_load' or 'resident_chat_v1' in capabilities) and (not json.loads(item['payload']).get('compare_base') or 'evaluation_comparison_v1' in capabilities) and (not json.loads(item['payload']).get('messages') or 'chat_messages_v1' in capabilities)), None)
    if row is None:
        return None
    lease = secrets.token_urlsafe(32)
    db.execute("UPDATE worker_tasks SET state='running',lease_hash=?,started_at=COALESCE(started_at,CURRENT_TIMESTAMP),updated_at=CURRENT_TIMESTAMP WHERE id=? AND state='queued'", (digest(lease), row['id']))
    return {'id':row['id'], 'kind':row['kind'], 'payload':json.loads(row['payload']), 'lease':lease}


def update(db, task_id, lease, state, result=None, error='', progress=None):
    row = db.execute('SELECT * FROM worker_tasks WHERE id=?', (task_id,)).fetchone()
    if row is None or not isinstance(lease,str) or not secrets.compare_digest(row['lease_hash'] or '',digest(lease)):
        raise PermissionError('Invalid task lease')
    if row['state'] in ('completed','failed','interrupted','cancelled'):
        return row['state']
    if row['state'] == 'cancelling' and state == 'running':
        db.execute('UPDATE worker_tasks SET updated_at=CURRENT_TIMESTAMP WHERE id=?',(task_id,))
        return 'cancelling'
    if row['state'] not in ('running','cancelling'):
        raise ValueError('Task is not running')
    if state == 'running':
        if progress is not None:
            if not isinstance(progress,dict) or len(canonical(progress)) > 1024:
                raise ValueError('Invalid task progress')
            if row['kind']=='playground' and progress.get('event')=='chat_stream':
                seq,text=progress.get('seq'),progress.get('text')
                if type(seq) is not int or seq<1 or not isinstance(text,str) or len(text)>160: raise ValueError('Invalid chat stream chunk')
                turn=db.execute("SELECT id,stream_seq,COALESCE(output,'') AS output FROM chat_turns WHERE task_id=?",(task_id,)).fetchone()
                if turn:
                    if seq>turn['stream_seq']+1: raise ValueError('Chat stream is out of order')
                    if seq==turn['stream_seq']+1:
                        if len(turn['output'])+len(text)>100000: raise ValueError('Chat response exceeds size limit')
                        db.execute("UPDATE chat_turns SET output=COALESCE(output,'')||?,stream_seq=? WHERE id=?",(text,seq,turn['id']))
            db.execute('UPDATE worker_tasks SET progress=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',(canonical(progress),task_id))
        else:
            db.execute('UPDATE worker_tasks SET updated_at=CURRENT_TIMESTAMP WHERE id=?',(task_id,))
        return 'running'
    if row['state'] == 'cancelling':
        state = 'cancelled'
    if state not in ('completed','failed','interrupted','cancelled') or not isinstance(error,str) or len(error)>4000:
        raise ValueError('Invalid task status')
    payload=json.loads(row['payload'])
    if state == 'completed' and payload.get('compare_base'):
        if not isinstance(result,dict) or not isinstance(result.get('base_aggregate'),dict) or not isinstance(result.get('examples'),list) or len(result['examples']) != len(payload['examples']) or any(not isinstance(item,dict) or not isinstance(item.get('base'),dict) for item in result['examples']):
            raise ValueError('Evaluation comparison is incomplete')
    if state=='completed' and row['kind']=='model_export' and not db.execute('SELECT 1 FROM model_exports WHERE task_id=? AND complete=1',(task_id,)).fetchone():
        raise ValueError('Merged export has not been verified')
    encoded = canonical(result) if result is not None else None
    if encoded and len(encoded.encode())>4*1024*1024:
        raise ValueError('Task result exceeds size limit')
    db.execute('UPDATE worker_tasks SET state=?,result=?,error=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',(state,encoded,error,task_id))
    if row['kind']=='playground':
        output=result.get('output') if state=='completed' and isinstance(result,dict) and isinstance(result.get('output'),str) else None
        db.execute('UPDATE chat_turns SET state=?,output=COALESCE(?,output),error=? WHERE task_id=?',(state,output,error,task_id))
        db.execute('UPDATE chat_conversations SET updated_at=CURRENT_TIMESTAMP WHERE id IN (SELECT conversation_id FROM chat_turns WHERE task_id=?)',(task_id,))
    if row['kind']=='model_check':
        db.execute('UPDATE model_catalog SET status=?,detail=? WHERE id=?',( 'verified' if state=='completed' else 'failed',error or ('GPU inference check passed' if state=='completed' else 'Model check did not complete'),payload['catalog_id']))
    return state
