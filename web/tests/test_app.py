import io
import zipfile
import base64
import json
import tempfile
import os
import unittest
from unittest.mock import patch
from pathlib import Path

from llmtron.app import handler_for
from llmtron.store import database, canonical
from llmtron import tasks, jobs


class FakeSocket:
    def __init__(self, request):
        self.input = io.BytesIO(request)
        self.output = io.BytesIO()

    def makefile(self, mode, *args, **kwargs):
        return self.input if 'r' in mode else self.output

    def sendall(self, data):
        self.output.write(data)


class ProjectAPITest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.handler = handler_for(Path(self.tmp.name) / 'data.sqlite3')
        with database(Path(self.tmp.name) / 'data.sqlite3') as db:
            tasks.install(db)
            db.execute("INSERT INTO model_catalog(model,revision,status,detail) VALUES ('HuggingFaceTB/SmolLM2-135M-Instruct','12fd25f77366fa6b3b4b768ec3050bf629380bac','verified','Test fixture')")

    def tearDown(self):
        self.tmp.cleanup()

    def request(self, method, path, data=None, authorization=None, admin=None):
        body = json.dumps(data).encode() if data is not None else b''
        request = f'{method} {path} HTTP/1.0\r\nContent-Type: application/json\r\nAuthorization: {authorization or ""}\r\nX-LLM-Tron-Admin: {admin or ""}\r\nContent-Length: {len(body)}\r\n\r\n'.encode() + body
        socket = FakeSocket(request)
        self.handler(socket, ('127.0.0.1', 1), None)
        headers, result = socket.output.getvalue().split(b'\r\n\r\n', 1)
        return int(headers.split(b' ', 2)[1]), json.loads(result)

    @patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker'})
    def test_chat_presence_tracks_open_pages_and_expires(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Chat','task_type':'text'})
        endpoint=f"/api/v1/projects/{project['id']}/chat/presence"
        heartbeat=lambda: self.request('POST','/api/v1/worker/heartbeat',{'name':'worker'},authorization='Bearer worker')[1]['chat_viewers']
        self.assertEqual(self.request('POST',endpoint,{'token':'bad','active':True})[0],400)
        for token in ('a'*32,'b'*32):
            self.assertEqual(self.request('POST',endpoint,{'token':token,'active':True})[0],200)
        self.assertEqual(heartbeat(),2)
        self.request('POST',endpoint,{'token':'a'*32,'active':False})
        self.assertEqual(heartbeat(),1)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            db.execute("UPDATE chat_presence SET updated_at=datetime('now','-91 seconds')")
        self.assertEqual(heartbeat(),0)

    @patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker', 'LLM_TRON_TRAINING_ENABLED':'1'})
    def test_project_chat_persists_idempotently_and_cleans_up(self):
        _, project=self.request('POST','/api/v1/projects',{'name':'Chat project','task_type':'text'})
        _, other=self.request('POST','/api/v1/projects',{'name':'Other','task_type':'text'})
        pid=project['id'];base=f'/api/v1/projects/{pid}'
        status,conversation=self.request('POST',base+'/conversations',{'system_prompt':'Be concise'})
        self.assertEqual(status,201);cid=conversation['id']
        self.assertEqual(self.request('GET',f"/api/v1/projects/{other['id']}/conversations/{cid}")[0],404)
        request={'kind':'playground','model_id':1,'input':'Hello','system_prompt':'Be concise','conversation_id':cid,'request_key':'request_1234567890'}
        status,task=self.request('POST',base+'/tasks',request);self.assertEqual(status,201)
        status,duplicate=self.request('POST',base+'/tasks',request);self.assertEqual((status,duplicate['id']),(200,task['id']))
        self.assertEqual(self.request('POST',base+'/tasks',{**request,'system_prompt':'Different'})[0],400)
        self.assertEqual(self.request('DELETE',base+f'/conversations/{cid}')[0],400)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db);tasks.install(db)
            self.assertIsNone(tasks.claim(db,[]));db.commit()
            claimed=tasks.claim(db,['chat_messages_v1']);db.commit();self.assertEqual(claimed['id'],task['id'])
            self.assertEqual(claimed['payload']['messages'],[{'role':'user','content':'Hello'}])
            tasks.update(db,task['id'],claimed['lease'],'running',progress={'event':'chat_stream','seq':1,'text':'Hi '});db.commit()
            tasks.update(db,task['id'],claimed['lease'],'running',progress={'event':'chat_stream','seq':1,'text':'Hi '});db.commit()
            with self.assertRaises(ValueError): tasks.update(db,task['id'],claimed['lease'],'running',progress={'event':'chat_stream','seq':3,'text':'bad'})
            db.rollback()
            self.assertEqual(db.execute('SELECT output FROM chat_turns WHERE task_id=?',(task['id'],)).fetchone()[0],'Hi ')
            tasks.update(db,task['id'],claimed['lease'],'running',progress={'event':'chat_stream','seq':2,'text':'there'});db.commit()
            tasks.update(db,task['id'],claimed['lease'],'completed',{'output':'Hi there'});db.commit()
        status,detail=self.request('GET',base+f'/conversations/{cid}');self.assertEqual(status,200)
        self.assertEqual((detail['turns'][0]['current_state'],detail['turns'][0]['output']),('completed','Hi there'))
        self.assertEqual(detail['turns'][0]['revision'],'12fd25f77366fa6b3b4b768ec3050bf629380bac')
        regen={**request,'request_key':'regenerate_1234567','regenerate_turn_id':detail['turns'][0]['id']}
        status,second=self.request('POST',base+'/tasks',regen);self.assertEqual(status,201)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db);tasks.install(db);claim=tasks.claim(db,['chat_messages_v1']);db.commit()
            self.assertEqual(claim['payload']['messages'],[{'role':'user','content':'Hello'}])
            tasks.update(db,second['id'],claim['lease'],'completed',{'output':'Hello again'});db.commit()
        following={**request,'request_key':'following_12345678','input':'Next'}
        status,third=self.request('POST',base+'/tasks',following);self.assertEqual(status,201)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db);tasks.install(db);claim=tasks.claim(db,['chat_messages_v1']);db.commit()
            self.assertEqual(claim['payload']['messages'],[{'role':'user','content':'Hello'},{'role':'assistant','content':'Hello again'},{'role':'user','content':'Next'}])
            tasks.update(db,third['id'],claim['lease'],'completed',{'output':'Done'});db.commit()
        interrupted={**request,'request_key':'interrupted_123456','input':'Partial'}
        status,fourth=self.request('POST',base+'/tasks',interrupted);self.assertEqual(status,201)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db);tasks.install(db);claim=tasks.claim(db,['chat_messages_v1']);db.commit()
            tasks.update(db,fourth['id'],claim['lease'],'running',progress={'event':'chat_stream','seq':1,'text':'unfinished'});db.commit()
            tasks.update(db,fourth['id'],claim['lease'],'cancelled');db.commit()
        turns=self.request('GET',base+f'/conversations/{cid}')[1]['turns']
        self.assertEqual((turns[-1]['current_state'],turns[-1]['output']),('cancelled','unfinished'))
        self.assertEqual(self.request('PUT',base+f'/conversations/{cid}',{'title':'My chat'})[1]['title'],'My chat')
        self.assertEqual(self.request('DELETE',base+f'/conversations/{cid}')[0],200)
        self.assertEqual(self.request('GET',base+f'/tasks/{task["id"]}')[0],404)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            self.assertIsNotNone(db.execute('SELECT 1 FROM task_cleanup_queue WHERE task_id=?',(task['id'],)).fetchone())

    @patch.dict(os.environ, {'LLM_TRON_TRAINING_ENABLED':'1'})
    def test_permanent_project_deletion_removes_conversations(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Chat cleanup','task_type':'text'})
        base=f"/api/v1/projects/{project['id']}"
        _,conversation=self.request('POST',base+'/conversations',{'system_prompt':''})
        self.assertEqual(self.request('DELETE',base+'?permanent=1')[0],200)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            tasks.install(db)
            self.assertIsNone(db.execute('SELECT 1 FROM chat_conversations WHERE id=?',(conversation['id'],)).fetchone())

    def test_existing_project_migrates_to_default_icon(self):
        import sqlite3
        path=Path(self.tmp.name)/'legacy.sqlite3'
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL, task_type TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
            db.execute("INSERT INTO projects(id,name,description,task_type) VALUES (1,'Legacy','kept','text')")
        with database(path) as db:
            row=db.execute('SELECT name,description,icon FROM projects WHERE id=1').fetchone()
            self.assertEqual(tuple(row),('Legacy','kept','cube'))
        with database(path) as db:
            self.assertEqual(db.execute('SELECT icon FROM projects WHERE id=1').fetchone()[0],'cube')

    def test_project_icon_persists_and_old_clients_keep_it(self):
        status, project = self.request('POST', '/api/v1/projects', {'name':'Icon test','task_type':'text','icon':'beaker'})
        self.assertEqual(status,201)
        self.assertEqual(project['icon'],'beaker')
        path=f"/api/v1/projects/{project['id']}"
        self.assertEqual(self.request('GET',path)[1]['icon'],'beaker')
        status, project = self.request('PUT',path,{'name':'Renamed','task_type':'text'})
        self.assertEqual(status,200)
        self.assertEqual(project['icon'],'beaker')
        status, project = self.request('PUT',path,{'name':'Renamed','task_type':'text','icon':'cube'})
        self.assertEqual(status,200)
        self.assertEqual(project['icon'],'cube')
        self.assertEqual(self.request('PUT',path,{'name':'Renamed','task_type':'text','icon':'not-an-icon'})[0],400)
        self.assertEqual(self.request('GET',path)[1]['icon'],'cube')
        self.assertEqual(self.request('POST','/api/v1/projects',{'name':'Default','task_type':'text'})[1]['icon'],'cube')

    def test_run_overview_uses_latest_attempt_and_retained_adapter_provenance(self):
        from llmtron import optimization
        _,project=self.request('POST','/api/v1/projects',{'name':'Evidence','task_type':'text'})
        base=f"/api/v1/projects/{project['id']}"
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db);optimization.install(db)
            db.execute("INSERT INTO versions(id,project_id,name,seed,sha256) VALUES (1,?,'Snapshot','1','hash')",(project['id'],))
            db.execute("INSERT INTO runs(id,project_id,version_id,name,base_model,config,status) VALUES (1,?,1,'Run','model','{}','completed')",(project['id'],))
            db.executemany("INSERT INTO job_attempts(id,run_id,lease_hash,state) VALUES (?,1,'hash','completed')",[(1,),(2,)])
            db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (1,'log',?)",(canonical({'event':'checkpoint','step':3,'best_step':3,'best_validation_loss':0.01}),))
            db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (2,'log',?)",(canonical({'event':'checkpoint','step':10,'best_step':8,'best_validation_loss':0.4}),))
            for name in ('adapter/adapter_config.json','adapter/adapter_model.safetensors','manifest.json'):
                db.execute("INSERT INTO job_artifacts(attempt_id,name,sha256,size) VALUES (2,?,'hash',1)",(name,))
        manifest=Path(self.tmp.name)/'artifacts'/'2'/'manifest.json';manifest.parent.mkdir(parents=True);manifest.write_text(json.dumps({'selected_checkpoint':10}))
        status,detail=self.request('GET',base+'/runs/1')
        self.assertEqual(status,200)
        self.assertEqual(detail['overview']['dataset_name'],'Snapshot')
        self.assertEqual((detail['overview']['attempt_id'],detail['overview']['best_step'],detail['overview']['best_validation_loss']),(2,8,0.4))
        self.assertTrue(detail['overview']['adapter_available'])
        self.assertEqual(detail['overview']['selected_checkpoint'],10)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            db.execute("DELETE FROM job_artifacts WHERE attempt_id=2 AND name='adapter/adapter_model.safetensors'")
        self.assertFalse(self.request('GET',base+'/runs/1')[1]['overview']['adapter_available'])

    def test_comparison_pages_are_bounded_searchable_and_keep_result_provenance(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Review','task_type':'text'})
        _,other=self.request('POST','/api/v1/projects',{'name':'Other','task_type':'text'})
        base=f"/api/v1/projects/{project['id']}"
        examples=[{'example_id':i,'input':f'question {i}','output':f'adapter answer {i}','reference':'reference','base':{'output':f'base answer {i}'}} for i in range(1,26)]
        payload={'model':'example/model','revision':'abc','version_id':1,'system_prompt':'Follow instructions','examples':[{'input':'private input'}]}
        result={'split':'validation','version_id':1,'aggregate':{'examples':25},'base_aggregate':{'examples':25},'examples':examples}
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            tasks.install(db)
            db.execute("INSERT INTO versions(id,project_id,name,seed,sha256) VALUES (1,?,'Snapshot','1','hash')",(project['id'],))
            db.execute("INSERT INTO worker_tasks(id,project_id,kind,payload,state,result) VALUES (1,?,'evaluation',?,'completed',?)",(project['id'],canonical(payload),canonical(result)))
        status,overview=self.request('GET',base+'/tasks/1?view=overview')
        self.assertEqual(status,200);self.assertNotIn('examples',json.loads(overview['result']));self.assertNotIn('examples',json.loads(overview['payload']))
        self.assertEqual(overview['dataset_name'],'Snapshot')
        status,first=self.request('GET',base+'/tasks/1/examples?page=1&page_size=10')
        self.assertEqual(status,200);self.assertEqual((first['total'],len(first['examples'])),(25,10));self.assertEqual(first['examples'][0]['example_id'],1)
        second=self.request('GET',base+'/tasks/1/examples?page=2&page_size=10')[1];self.assertEqual(second['examples'][0]['example_id'],11)
        self.assertEqual(self.request('GET',base+'/tasks/1/examples?search=question%2025')[1]['examples'][0]['example_id'],25)
        self.assertEqual(self.request('GET',base+'/tasks/1/examples?page=1&page_size=21')[0],400)
        self.assertEqual(self.request('GET',f"/api/v1/projects/{other['id']}/tasks/1/examples")[0],404)
        self.assertEqual(self.request('PUT',base+'/tasks/1/judgments/1',{'choice':'adapter','result_hash':first['result_hash']})[0],200)
        filtered=self.request('GET',base+'/tasks/1/examples?review=adapter')[1]
        self.assertEqual((filtered['total'],filtered['counts']['adapter'],filtered['examples'][0]['example_id']),(1,1,1))
        self.assertEqual(self.request('GET',base+'/tasks/1/examples?review=unreviewed')[1]['total'],24)
        self.assertEqual(self.request('PUT',base+'/tasks/1/judgments/2',{'choice':'skip','result_hash':first['result_hash']})[0],200)
        self.assertEqual(self.request('GET',base+'/tasks/1/examples?review=reviewed')[1]['total'],1)
        self.assertEqual(self.request('GET',base+'/tasks/1/examples?review=skip')[1]['total'],1)
        self.assertEqual(len(json.loads(self.request('GET',base+'/tasks/1')[1]['result'])['examples']),25)

    def test_paginated_lists_and_compact_card_summaries(self):
        from llmtron import optimization
        _,project=self.request('POST','/api/v1/projects',{'name':'Pages','task_type':'text'})
        pid=project['id']; base=f'/api/v1/projects/{pid}'
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db); tasks.install(db); optimization.install(db)
            db.execute("INSERT INTO versions(id,project_id,name,seed,sha256) VALUES (1,?,'v','1','hash')",(pid,))
            for i in range(1,14):
                db.execute("INSERT INTO runs(id,project_id,version_id,name,base_model,config,status) VALUES (?,?,1,?,'model',?,'completed')",(i,pid,f'run {i}',canonical({'checkpoint_policy':'best_latest'})))
                db.execute("INSERT INTO job_attempts(id,run_id,lease_hash,state) VALUES (?,?,'hash','completed')",(i,i))
                db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(i,canonical({'step':i,'loss':1.5,'validation_loss':.5})))
            study=db.execute("INSERT INTO optimization_studies(project_id,source_run_id,name,search_space,trial_limit,state) VALUES (?,1,'study','{}',10,'completed')",(pid,)).lastrowid
            db.execute("INSERT INTO optimization_trials(study_id,number,run_id,params) VALUES (?,1,13,'{}')",(study,))
            for i in range(1,14):
                payload=canonical({'model':'model','version_id':1,'examples':[{'input':'large','output':'x'}]})
                result=canonical({'aggregate':{'examples':1,'exact_match':0},'examples':[{'input':'secret sample','output':'Hello','reference':'hello','metrics':{'exact_match':False}}]})
                db.execute("INSERT INTO worker_tasks(id,project_id,kind,payload,state,result) VALUES (?,?,'evaluation',?,'completed',?)",(i,pid,payload,result))
        status,first=self.request('GET',base+'/runs?page=1&page_size=5&standalone=1')
        self.assertEqual(status,200);self.assertEqual((first['total'],len(first['runs'])),(12,5));self.assertNotIn(13,[r['id'] for r in first['runs']])
        self.assertEqual(self.request('GET',base+'/runs?page=3&page_size=5&standalone=1')[1]['total'],12)
        self.assertEqual(len(self.request('GET',base+'/runs')[1]['runs']),13)
        slim=self.request('GET',base+'/runs?page=1&page_size=5&standalone=1&compact=1')[1]
        self.assertEqual(len(slim['runs']),5);self.assertNotIn('checkpoint_policy',slim['runs'][0]['config'])
        self.assertEqual(self.request('GET',base+'/runs?choices=adapters')[1]['runs'],[])
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            for name in ('adapter_config.json','adapter_model.safetensors'):
                db.execute("INSERT INTO job_artifacts(attempt_id,name,sha256,size) VALUES (1,?,'hash',1)",('adapter/'+name,))
        self.assertEqual([r['id'] for r in self.request('GET',base+'/runs?choices=adapters')[1]['runs']],[1])
        compact=self.request('GET',base+'/runs/1?summary=1')[1]
        self.assertEqual(compact,{'summary':{'validationLoss':.5,'lastLoss':1.5,'lastStep':1}})
        listed=self.request('GET',base+'/tasks?kind=evaluation&page=2&page_size=5')[1]
        self.assertEqual((listed['total'],len(listed['tasks'])),(13,5))
        self.assertTrue(all('payload' not in task and 'result' not in task for task in listed['tasks']))
        summary=self.request('GET',base+'/tasks/1?summary=1')[1]['summary']
        self.assertEqual((summary['examples'],summary['exact'],summary['ignoreCase']),(1,0,1))
        self.assertNotIn('secret sample',json.dumps(summary))
        groups=self.request('GET',base+'/optimizations?page=1&page_size=5&summary=1')[1]
        self.assertEqual(groups['total'],1);self.assertEqual(groups['studies'][0]['summary']['best_loss'],.5)
        self.assertNotIn('trials',groups['studies'][0])
        self.assertEqual(self.request('GET',base+'/runs?page=0')[0],400)

    def test_import_preview_skips_exact_duplicates_and_keeps_conflicts(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Imports','task_type':'text'})
        base=f"/api/v1/projects/{project['id']}"
        self.request('POST',base+'/examples',{'input':'same','output':'answer'})
        rows=[{'input':'same','output':'answer'},{'input':'same','output':'answer'},
              {'input':'new','output':'one'},{'input':'new','output':'one'},
              {'input':'same','output':'different'},{'input':'same','output':'answer','split':'train'},
              {'input':'same','output':'answer','provenance':{'id':'source-2'}},
              {'input':' same','output':'answer'}]
        payload={'content':'\n'.join(json.dumps(row) for row in rows),'skip_duplicates':True}
        status,preview=self.request('POST',base+'/imports',{**payload,'preview':True})
        self.assertEqual(status,200);self.assertEqual((preview['total'],preview['count'],preview['skipped'],preview['conflicts']),(8,5,3,3))
        self.assertEqual(len(self.request('GET',base+'/examples')[1]['examples']),1)
        status,result=self.request('POST',base+'/imports',payload)
        self.assertEqual(status,201);self.assertEqual((result['count'],result['skipped'],result['conflicts']),(5,3,3))
        examples=self.request('GET',base+'/examples')[1]['examples'];self.assertEqual(len(examples),6)
        self.assertTrue(any(e.get('source',{}).get('id')=='source-2' for e in examples))
        _,again=self.request('POST',base+'/imports',payload)
        self.assertEqual((again['count'],again['skipped'],again['import_id']),(0,8,None))
        _,legacy=self.request('POST',base+'/imports',{'content':json.dumps(rows[0])})
        self.assertEqual((legacy['count'],legacy['skipped']),(1,0))

    def test_permanent_project_deletion_removes_only_its_data(self):
        from llmtron import optimization
        _,project=self.request('POST','/api/v1/projects',{'name':'Delete all','task_type':'text'})
        _,other=self.request('POST','/api/v1/projects',{'name':'Keep','task_type':'text'})
        pid=project['id'];base=f'/api/v1/projects/{pid}'
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db); tasks.install(db); optimization.install(db)
            db.execute("INSERT INTO examples(id,project_id,input,output,label_origin,review_state) VALUES (1,?,'a','b','human','reviewed')",(pid,))
            db.execute("INSERT INTO examples(id,project_id,input,output,label_origin,review_state) VALUES (2,?,'keep','yes','human','reviewed')",(other['id'],))
            db.execute("INSERT INTO versions(id,project_id,name,seed,sha256) VALUES (1,?,'v','1','hash')",(pid,))
            db.execute("INSERT INTO version_examples(version_id,example_id,split,snapshot) VALUES (1,1,'train','{}')")
            db.execute("INSERT INTO runs(id,project_id,version_id,name,base_model,config,status) VALUES (1,?,1,'r','model','{}','completed')",(pid,))
            db.execute("INSERT INTO job_attempts(id,run_id,lease_hash,state) VALUES (1,1,'hash','completed')")
            db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (1,'log','event')")
            db.execute("INSERT INTO job_artifacts(attempt_id,name,sha256,size) VALUES (1,'manifest.json','hash',1)")
            study=db.execute("INSERT INTO optimization_studies(project_id,source_run_id,name,search_space,trial_limit,state) VALUES (?,1,'study','{}',2,'completed')",(pid,)).lastrowid
            db.execute("INSERT INTO optimization_trials(study_id,number,run_id,params) VALUES (?,1,1,'{}')",(study,))
            db.execute("INSERT INTO worker_tasks(id,project_id,kind,payload,state) VALUES (1,?,'evaluation','{}','completed')",(pid,))
            db.execute("INSERT INTO project_prompts(project_id,name,content,sha256) VALUES (?,'p','hi','hash')",(pid,))
            db.execute("CREATE TABLE sweeps (id INTEGER PRIMARY KEY,project_id INTEGER NOT NULL,name TEXT NOT NULL,source_run_id INTEGER NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,deleted_at TEXT)")
            db.execute("CREATE TABLE sweep_runs (sweep_id INTEGER NOT NULL REFERENCES sweeps(id),run_id INTEGER NOT NULL REFERENCES runs(id),PRIMARY KEY(sweep_id,run_id))")
            db.execute("INSERT INTO sweeps(id,project_id,name,source_run_id) VALUES (1,?,'old',1)",(pid,))
            db.execute("INSERT INTO sweep_runs(sweep_id,run_id) VALUES (1,1)")
        artifact=Path(self.tmp.name)/'artifacts'/'1';artifact.mkdir(parents=True);(artifact/'manifest.json').write_text('x')
        status,result=self.request('DELETE',base+'?permanent=1')
        self.assertEqual(status,200);self.assertTrue(result['permanent']);self.assertFalse(artifact.exists())
        self.assertEqual(self.request('GET',base)[0],404);self.assertEqual(self.request('GET',f"/api/v1/projects/{other['id']}")[0],200)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            for table in ('runs','job_attempts','job_events','job_artifacts','versions','version_examples','optimization_studies','optimization_trials','sweeps','sweep_runs','worker_tasks','project_prompts'):
                self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0,table)
            self.assertEqual(db.execute('SELECT count(*) FROM examples WHERE project_id=?',(other['id'],)).fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM model_catalog').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM run_cleanup_queue WHERE attempt_id=1 AND web_done=1').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM task_cleanup_queue WHERE task_id=1').fetchone()[0],1)

    def test_permanent_project_deletion_blocks_active_or_cross_project_work(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Busy','task_type':'text'})
        _,other=self.request('POST','/api/v1/projects',{'name':'Other','task_type':'text'})
        pid=project['id'];base=f'/api/v1/projects/{pid}'
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db);tasks.install(db)
            db.execute("INSERT INTO versions(id,project_id,name,seed,sha256) VALUES (1,?,'v','1','hash')",(pid,))
            db.execute("INSERT INTO runs(id,project_id,version_id,name,base_model,config,status) VALUES (1,?,1,'r','model','{}','queued')",(pid,))
            db.execute("INSERT INTO job_attempts(id,run_id,lease_hash,state) VALUES (1,1,'hash','completed')")
        self.assertEqual(self.request('DELETE',base+'?permanent=1')[0],400)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            db.execute("UPDATE runs SET status='completed' WHERE id=1")
            db.execute("INSERT INTO worker_tasks(project_id,kind,payload,state) VALUES (?,'evaluation',?,'completed')",(other['id'],canonical({'adapter_attempt_id':1})))
        self.assertEqual(self.request('DELETE',base+'?permanent=1')[0],400)
        self.assertEqual(self.request('GET',base)[0],200)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            self.assertEqual(db.execute('SELECT count(*) FROM runs WHERE id=1').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM run_cleanup_queue').fetchone()[0],0)

    def test_reruns_and_stats(self):
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker-secret','LLM_TRON_TRAINING_ENABLED':'1'}):
            _,project=self.request('POST','/api/v1/projects',{'name':'Retries','task_type':'text'})
            base=f"/api/v1/projects/{project['id']}"
            for n in range(4): self.request('POST',base+'/examples',{'input':str(n),'output':'answer'})
            _,version=self.request('POST',base+'/versions',{'name':'v'})
            _,run=self.request('POST',base+'/runs',{'name':'first','base_model':'HuggingFaceTB/SmolLM2-135M-Instruct','version_id':version['id']})
            self.assertEqual(self.request('POST',base+f"/runs/{run['id']}/queue",{})[0],200)
            self.assertEqual(self.request('POST',base+f"/runs/{run['id']}/cancel",{})[0],200)
            status,retry=self.request('POST',base+f"/runs/{run['id']}/rerun",{})
            self.assertEqual(status,201);self.assertNotEqual(retry['run_id'],run['id'])
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                tasks.install(db)
                tid=db.execute("INSERT INTO worker_tasks(project_id,kind,payload,state) VALUES (?,'evaluation','{}','completed')",(project['id'],)).lastrowid
            self.assertEqual(self.request('POST',base+f'/tasks/{tid}/rerun',{})[0],201)
            status,stats=self.request('GET','/api/v1/stats');self.assertEqual(status,200);self.assertEqual(stats['examples'],4)
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                from llmtron import jobs
                jobs.install(db)
                aid=db.execute("INSERT INTO job_attempts(run_id,lease_hash,state) VALUES (?,'hash','completed')",(run['id'],)).lastrowid
                db.executemany("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",[(aid,'not json'),(aid,'{"step":1}'),(aid,'{"step":7}')])
            status,stats=self.request('GET','/api/v1/stats'); self.assertEqual(status,200); self.assertEqual(stats['recorded_steps'],7)
            self.assertEqual(len(stats['daily']),30)
            self.assertEqual(stats['daily'][-1]['examples'],4)
            self.assertEqual(stats['daily'][-1]['step_events'],2)
            self.assertEqual(stats['daily'][-1]['completed_runs'],1)
            self.assertEqual(stats['daily'][-1]['evaluations'],1)
            self.assertEqual(stats['review_states'],[{'name':'unreviewed','count':4}])
            self.assertEqual(sum(x['count'] for x in stats['snapshot_splits']),4)
            self.assertEqual(sum(x['count'] for x in stats['run_states']),2)
            self.assertEqual(sum(x['count'] for x in stats['model_runs']),2)
            self.assertEqual({x['name']:x['count'] for x in stats['evaluation_states']},{'completed':1,'queued':1})
            self.assertEqual(len(stats['recent_runs']),2)
            self.assertTrue(all(day['examples']==0 for day in stats['daily'][:-1]))
            partial={}
            for part in ('overview','activity','breakdown'):
                status,body=self.request('GET',f'/api/v1/stats?part={part}');self.assertEqual(status,200);partial.update(body)
            self.assertEqual(partial,stats)
            self.assertEqual(self.request('GET','/api/v1/stats?part=unknown')[0],400)
            self.assertEqual(self.request('PUT','/api/v1/settings/gpu',{'max_sequence_length':512})[0],200)
            status,_=self.request('POST',base+'/runs',{'name':'too long','base_model':'HuggingFaceTB/SmolLM2-135M-Instruct','version_id':version['id'],'config':{'max_seq_length':2048}})
            self.assertEqual(status,400)

    def test_snapshot_removal_preserves_history_and_blocks_active_run(self):
        with patch.dict(os.environ, {'LLM_TRON_TRAINING_ENABLED':'1'}):
            _, project=self.request('POST','/api/v1/projects',{'name':'Snapshots','task_type':'text'})
            base=f"/api/v1/projects/{project['id']}"
            for n in range(4): self.request('POST',base+'/examples',{'input':str(n),'output':'answer'})
            _,version=self.request('POST',base+'/versions',{'name':'snapshot'})
            _,run=self.request('POST',base+'/runs',{'name':'run','base_model':'HuggingFaceTB/SmolLM2-135M-Instruct','version_id':version['id']})
            self.assertEqual(self.request('POST',base+f"/runs/{run['id']}/queue",{})[0],200)
            self.assertEqual(self.request('DELETE',base+f"/versions/{version['id']}")[0],400)
            self.assertEqual(self.request('POST',base+f"/runs/{run['id']}/cancel",{})[0],200)
            self.assertEqual(self.request('DELETE',base+f"/versions/{version['id']}")[0],200)
            self.assertEqual(self.request('GET',base+'/versions')[1]['versions'],[])
            self.assertEqual(self.request('GET',base+f"/versions/{version['id']}")[0],200)
            self.assertEqual(self.request('GET',base+f"/runs/{run['id']}")[0],200)
            self.assertEqual(self.request('POST',base+f"/runs/{run['id']}/rerun",{})[0],400)
            self.assertEqual(self.request('POST',base+'/runs',{'name':'new','base_model':run['base_model'],'version_id':version['id']})[0],400)
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                self.assertEqual(db.execute('SELECT count(*) FROM version_examples WHERE version_id=?',(version['id'],)).fetchone()[0],4)

    def test_edited_rerun_preserves_source_prompt_and_original_run(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Retries','task_type':'text'})
        base=f"/api/v1/projects/{project['id']}"
        for n in range(4): self.request('POST',base+'/examples',{'input':str(n),'output':'answer'})
        _,version=self.request('POST',base+'/versions',{'name':'snapshot'})
        _,prompt=self.request('POST',base+'/prompts',{'name':'Original','content':'Original system instructions'})
        _,old=self.request('POST',base+'/runs',{'name':'first','base_model':'HuggingFaceTB/SmolLM2-135M-Instruct','version_id':version['id'],'config':{'prompt_id':prompt['id'],'steps':10}})
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            db.execute("UPDATE runs SET status='completed' WHERE id=?",(old['id'],))
        payload={'name':'edited','base_model':old['base_model'],'version_id':version['id'],'source_run_id':old['id'],'config':{'steps':20,'use_source_prompt':True}}
        status,new=self.request('POST',base+'/runs',payload)
        self.assertEqual(status,201);config=json.loads(new['config'])
        self.assertEqual(config['system_prompt'],'Original system instructions');self.assertEqual(config['steps'],20);self.assertEqual(config['source_run_id'],old['id']);self.assertEqual(config['model_revision'],json.loads(old['config'])['model_revision'])
        original=self.request('GET',base+f"/runs/{old['id']}")[1]['run']
        self.assertEqual(json.loads(original['config'])['steps'],10);self.assertEqual(original['status'],'completed')
        self.assertEqual(self.request('POST',base+'/runs',{**payload,'source_run_id':999})[0],400)

    def test_paged_examples_preserve_search_provenance_and_metrics(self):
        _, project=self.request('POST','/api/v1/projects',{'name':'Pages','task_type':'text'})
        base=f"/api/v1/projects/{project['id']}"
        for n in range(25):
            self.request('POST',base+'/examples',{'input':'Ångström' if n in (0,1) else f'Input {n}','output':'output','review_state':'reviewed' if n==0 else 'unreviewed'})
        all_rows=self.request('GET',base+'/examples')[1]['examples']
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            db.execute('INSERT INTO example_sources(example_id,source_id,original_split,source_record) VALUES (?,?,?,?)',(all_rows[0]['id'],'source-abc','train',json.dumps({'content_hash':'abc','group_id':'g'})))
        status, page=self.request('GET',base+'/examples?page=1&page_size=9')
        self.assertEqual(status,200);self.assertEqual(page['total'],25);self.assertEqual(len(page['examples']),9)
        self.assertEqual(page['metrics']['total'],25);self.assertEqual(page['metrics']['duplicate_count'],2)
        self.assertEqual(page['metrics']['review_states']['reviewed'],1)
        fast=self.request('GET',base+'/examples?page=1&page_size=9&include_metrics=0')[1]
        self.assertEqual(fast['working_total'],25);self.assertNotIn('metrics',fast);self.assertIsNone(fast['examples'][0]['duplicate_input'])
        summary=self.request('GET',base+'/summary?duplicates=1')[1]
        self.assertEqual(set(summary['duplicate_ids']),{all_rows[0]['id'],all_rows[1]['id']})
        self.assertEqual(fast['examples'][0]['source']['id'],'source-abc')
        self.assertTrue(page['examples'][0]['duplicate_input']);self.assertEqual(page['examples'][0]['source']['id'],'source-abc')
        self.assertEqual(len(self.request('GET',base+'/examples?page=3&page_size=9')[1]['examples']),7)
        self.assertEqual(self.request('GET',base+'/examples?page=1&search=%C3%A5NGSTR%C3%96M')[1]['total'],2)
        self.assertEqual(self.request('GET',base+'/examples?page=1&search=source-abc')[1]['total'],1)
        self.assertEqual(self.request('GET',base+'/examples?page=0')[0],400)
        self.assertEqual(self.request('GET',base+'/summary')[1]['total'],25)
        self.assertEqual(len(self.request('GET',base+'/examples')[1]['examples']),25)

    def test_sweep_creation_is_no_longer_supported(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Removed sweep','task_type':'text'})
        base=f"/api/v1/projects/{project['id']}"
        for n in range(4): self.request('POST',base+'/examples',{'input':str(n),'output':'answer'})
        _,version=self.request('POST',base+'/versions',{'name':'snapshot'})
        payload={'name':'grid','base_model':'HuggingFaceTB/SmolLM2-135M-Instruct','version_id':version['id'],'sweep_grid':{'seed':[42,123]}}
        self.assertEqual(self.request('POST',base+'/runs',payload)[0],400)
        self.assertEqual(self.request('POST',base+'/sweeps',{})[0],404)
        self.assertEqual(self.request('GET',base+'/runs')[1]['runs'],[])

    def test_optuna_workflow_creates_and_schedules_trials(self):
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker','LLM_TRON_TRAINING_ENABLED':'1'}):
            _,project=self.request('POST','/api/v1/projects',{'name':'Optimize','task_type':'text'})
            base=f"/api/v1/projects/{project['id']}"
            for n in range(10): self.request('POST',base+'/examples',{'input':f'input {n}','output':'output'})
            _,version=self.request('POST',base+'/versions',{'name':'snapshot'})
            config={'settings_version':2,'budget_mode':'epochs','epochs':2,'steps':10,'batch_size':1,
                    'gradient_accumulation_steps':1,'lora_rank':8,'lora_alpha':16,'lora_dropout':.05,
                    'learning_rate':.0001,'scheduler':'cosine','warmup_ratio':.05,'weight_decay':.01,
                    'eval_interval':2,'checkpoint_policy':'best_latest'}
            payload={'name':'study','base_model':'HuggingFaceTB/SmolLM2-135M-Instruct','version_id':version['id'],
                     'config':config,'optimization':{'trial_limit':3,'space':{'learning_rate':[.00001,.0005]}}}
            status,group=self.request('POST',base+'/runs',payload)
            self.assertEqual(status,201,group); sid=group['study']['id']
            self.assertEqual(group['study']['state'],'draft');self.assertEqual(group['trials'],[])
            self.assertEqual(self.request('POST',base+f'/optimizations/{sid}/start',{})[0],200)
            auth='Bearer worker'; claim='/api/v1/worker/jobs/claim'
            job=self.request('POST',claim,{'capabilities':['advanced_training_v1']},authorization=auth)[1]['job']
            self.assertIsNotNone(job);self.assertEqual(job['run']['name'],'study · trial 1')
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(job['attempt_id'],json.dumps({'step':9,'loss':1.0})))
                db.executemany("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",[(job['attempt_id'],json.dumps({'event':'validation_progress','completed':i,'total':110})) for i in range(105)])
            activity=self.request('GET','/api/v1/capabilities')[1]['worker']['activity']
            self.assertEqual(activity['group']['kind'],'optuna');self.assertEqual(activity['group']['total'],3)
            self.assertEqual(activity['group']['completed'],0);self.assertEqual(activity['current_step'],9)
            listed=self.request('GET',base+'/runs')[1]['runs'];self.assertEqual(listed[0]['optimization_id'],sid)
            self.assertEqual(self.request('POST',base+f'/optimizations/{sid}/cancel',{})[0],200)
            self.assertEqual(self.request('POST',f"/api/v1/worker/jobs/{job['attempt_id']}/status",{'lease':job['lease']},authorization=auth)[1]['state'],'cancelling')
            self.assertEqual(self.request('DELETE',base+f'/optimizations/{sid}')[0],400)
            self.assertEqual(self.request('POST',f"/api/v1/worker/jobs/{job['attempt_id']}/update",{'lease':job['lease'],'state':'cancelled'},authorization=auth)[0],200)
            trial_id=job['run']['id']
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                db.execute("INSERT INTO job_artifacts(attempt_id,name,sha256,size) VALUES (?,'adapter/adapter_model.safetensors','hash',1)",(job['attempt_id'],))
                other=db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,?, 'independent','model','{}','draft')",(project['id'],version['id'])).lastrowid
            self.assertEqual(self.request('DELETE',base+f'/optimizations/{sid}')[0],200)
            visible=self.request('GET',base+'/runs')[1]['runs']
            self.assertEqual([r['id'] for r in visible],[other])
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                self.assertIsNone(db.execute('SELECT id FROM runs WHERE id=?',(trial_id,)).fetchone())
                self.assertEqual(db.execute('SELECT count(*) FROM job_artifacts WHERE attempt_id=?',(job['attempt_id'],)).fetchone()[0],0)
                self.assertEqual(db.execute('SELECT count(*) FROM run_cleanup_queue WHERE attempt_id=?',(job['attempt_id'],)).fetchone()[0],1)

    def test_training_time_estimate_uses_completed_steps(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Timing','task_type':'text'})
        base=f"/api/v1/projects/{project['id']}"
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db)
            db.execute("INSERT INTO versions(id,project_id,name,seed,sha256) VALUES (1,?,'v','42','hash')",(project['id'],))
            rid=db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,1,'r','example/model',?,'completed')",(project['id'],json.dumps({'steps':100}))).lastrowid
            aid=db.execute("INSERT INTO job_attempts(run_id,lease_hash,state,created_at,updated_at) VALUES (?,'hash','completed',datetime('now','-100 seconds'),datetime('now'))",(rid,)).lastrowid
            db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(aid,json.dumps({'status':'completed','completed_steps':10})))
        status,data=self.request('GET',base+'/training-estimate?model=example%2Fmodel')
        self.assertEqual(status,200);self.assertEqual(data['samples'],1)
        self.assertAlmostEqual(data['seconds_per_step'],10,places=2)
        self.assertIsNone(self.request('GET',base+'/training-estimate?model=another%2Fmodel')[1]['seconds_per_step'])

    def test_bulk_example_cleanup_previews_guards_and_preserves_snapshots(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Cleanup','task_type':'text'}); pid=project['id']; base=f'/api/v1/projects/{pid}'
        _,other=self.request('POST','/api/v1/projects',{'name':'Other cleanup','task_type':'text'})
        _,other_example=self.request('POST',f"/api/v1/projects/{other['id']}/examples",{'input':'keep other','output':'yes'})
        content='\n'.join(json.dumps({'id':f'recipe-{i}','input':f'bad {i}','output':'recipe'}) for i in range(4))
        status,imported=self.request('POST',base+'/imports',{'filename':'recipes.jsonl','content':content})
        self.assertEqual(status,201); import_id=imported['import_id']
        _,manual=self.request('POST',base+'/examples',{'input':'keep me','output':'yes'})
        all_examples=self.request('GET',base+'/examples')[1]['examples']
        imported_ids=[item['id'] for item in all_examples if item.get('import_id')==import_id]
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            vid=db.execute("INSERT INTO versions(project_id,name,seed,sha256) VALUES (?,'saved','42','hash')",(pid,)).lastrowid
            db.execute('INSERT INTO version_examples(version_id,example_id,split,snapshot) VALUES (?,?,?,?)',(vid,imported_ids[0],'valid',json.dumps({'input':'bad 0','output':'recipe'})))
        imports=self.request('GET',base+'/imports')[1]['imports'];self.assertEqual(imports[0]['working_count'],4)
        endpoint=base+'/examples/cleanup'; select={'scope':'import','import_id':import_id,'search':''}
        status,preview=self.request('POST',endpoint,{**select,'preview':True})
        self.assertEqual(status,200);self.assertEqual((preview['count'],preview['snapshots']),(4,1))
        self.assertEqual(self.request('POST',f"/api/v1/projects/{other['id']}/examples/cleanup",{**select,'preview':True})[0],400)
        with database(Path(self.tmp.name)/'data.sqlite3') as db: db.execute('UPDATE examples SET output=? WHERE id=?',('edited',imported_ids[1]))
        status,_=self.request('POST',endpoint,{**select,'preview':False,'token':preview['token']});self.assertEqual(status,400)
        preview=self.request('POST',endpoint,{**select,'preview':True})[1]
        status,result=self.request('POST',endpoint,{**select,'preview':False,'token':preview['token']})
        self.assertEqual((status,result['deleted']),(200,4))
        remaining=self.request('GET',base+'/examples')[1]['examples'];self.assertEqual([e['id'] for e in remaining],[manual['id']])
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            self.assertEqual(db.execute('SELECT count(*) FROM version_examples WHERE version_id=?',(vid,)).fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM imports WHERE id=?',(import_id,)).fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM example_sources').fetchone()[0],0)
        search=self.request('POST',endpoint,{'scope':'search','search':'KEEP','import_id':None,'preview':True})[1]
        self.assertEqual(search['count'],1)
        self.assertEqual(self.request('POST',endpoint,{'scope':'search','search':'','import_id':None,'preview':True})[0],400)
        self.assertEqual(self.request('POST',endpoint,{'scope':'all','search':'','import_id':None,'preview':False,'token':search['token']})[0],200)
        _,created=self.request('POST',base+'/examples',{'input':'new','output':'yes'})
        self.assertGreater(created['id'],max([manual['id'],*imported_ids]))
        self.assertEqual(self.request('GET',f"/api/v1/projects/{other['id']}/examples")[1]['examples'][0]['id'],other_example['id'])

    @patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker', 'LLM_TRON_TRAINING_ENABLED':'1'})
    def test_chat_preload_respects_queue_and_worker_capability(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Chat','task_type':'text'});base=f"/api/v1/projects/{project['id']}"
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db);tasks.install(db)
            model=db.execute("INSERT INTO model_catalog(model,revision,status) VALUES ('example/model',?,'verified')",('a'*40,)).lastrowid
        data={'kind':'chat_load','model_id':model}
        self.assertEqual(self.request('POST',base+'/tasks',data)[0],400)
        self.request('POST','/api/v1/worker/heartbeat',{'name':'worker','details':{'capabilities':['resident_chat_v1']}},authorization='Bearer worker')
        status,created=self.request('POST',base+'/tasks',data);self.assertEqual(status,201)
        self.assertEqual(self.request('POST',base+'/tasks',data)[0],400)
        self.assertIsNone(self.request('POST','/api/v1/worker/tasks/claim',{'capabilities':[]},authorization='Bearer worker')[1]['task'])
        claimed=self.request('POST','/api/v1/worker/tasks/claim',{'capabilities':['resident_chat_v1']},authorization='Bearer worker')[1]['task']
        self.assertEqual(claimed['id'],created['id']);self.assertEqual(claimed['kind'],'chat_load')
        self.assertEqual(self.request('POST',f"/api/v1/worker/tasks/{claimed['id']}/update",{'lease':claimed['lease'],'state':'completed','result':{'ready':True}},authorization='Bearer worker')[0],200)
        self.assertEqual(self.request('DELETE',base+f"/tasks/{claimed['id']}")[0],200)

    def test_model_library_paginates_only_existing_adapters(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Library','task_type':'text'})
        pid=project['id']; base=f'/api/v1/projects/{pid}'
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db)
            db.execute("INSERT INTO versions(id,project_id,name,seed,sha256) VALUES (1,?,'v','1','hash')",(pid,))
            for run_id in range(1,7):
                db.execute("INSERT INTO runs(id,project_id,version_id,name,base_model,config,status) VALUES (?,?,1,?,'example/model','{}','completed')",(run_id,pid,f'Run {run_id}'))
                db.execute("INSERT INTO job_attempts(id,run_id,lease_hash,state) VALUES (?,?,'hash','completed')",(run_id,run_id))
                for name in ('adapter_config.json','adapter_model.safetensors'):
                    if run_id==6: continue  # Pruned metadata
                    path=Path(self.tmp.name)/'artifacts'/str(run_id)/'adapter'/name
                    path.parent.mkdir(parents=True,exist_ok=True)
                    if not (run_id==5 and name=='adapter_model.safetensors'): path.write_bytes(b'valid')
                    db.execute('INSERT INTO job_artifacts(attempt_id,name,sha256,size) VALUES (?,?,?,?)',(run_id,'adapter/'+name,'hash',5 if run_id!=4 else 6))
            db.execute('UPDATE runs SET deleted_at=CURRENT_TIMESTAMP WHERE id=3')
        first=self.request('GET',base+'/model-library?page=1&page_size=1')[1]
        second=self.request('GET',base+'/model-library?page=2&page_size=1')[1]
        third=self.request('GET',base+'/model-library?page=3&page_size=1')[1]
        self.assertEqual((first['total'],second['total'],third['total']),(2,2,2))
        self.assertEqual([row['id'] for row in first['adapters']],[2])
        self.assertEqual([row['id'] for row in second['adapters']],[1])
        self.assertEqual(third['adapters'],[])

    @patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker', 'LLM_TRON_TRAINING_ENABLED':'1'})
    def test_merged_export_is_capability_gated_and_transfer_is_verified(self):
        import hashlib
        _,project=self.request('POST','/api/v1/projects',{'name':'Export','task_type':'text'});pid=project['id'];base=f'/api/v1/projects/{pid}'
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db);tasks.install(db)
            db.execute("INSERT INTO versions(id,project_id,name,seed,sha256) VALUES (1,?,'v','1','hash')",(pid,))
            db.execute("INSERT INTO runs(id,project_id,version_id,name,base_model,config,status) VALUES (1,?,1,'Adapter','example/model',?,'completed')",(pid,canonical({'model_revision':'a'*40})))
            db.execute("INSERT INTO job_attempts(id,run_id,lease_hash,state) VALUES (1,1,'hash','completed')")
            for name in ('adapter_config.json','adapter_model.safetensors'):
                content=name.encode();path=Path(self.tmp.name)/'artifacts'/'1'/'adapter'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(content)
                db.execute('INSERT INTO job_artifacts(attempt_id,name,sha256,size) VALUES (1,?,?,?)',('adapter/'+name,hashlib.sha256(content).hexdigest(),len(content)))
        library=self.request('GET',base+'/model-library?page=1&page_size=12')[1]
        self.assertTrue(library['adapters'][0]['available']);self.assertEqual(library['adapters'][0]['revision'],'a'*40)
        status,queued=self.request('POST',base+'/exports',{'run_id':1});self.assertEqual(status,201);tid=queued['id']
        self.assertEqual(self.request('POST',base+'/exports',{'run_id':1})[0],400)
        self.assertIsNone(self.request('POST','/api/v1/worker/tasks/claim',{'capabilities':[]},authorization='Bearer worker')[1]['task'])
        task=self.request('POST','/api/v1/worker/tasks/claim',{'capabilities':['merged_export_v1']},authorization='Bearer worker')[1]['task'];self.assertEqual(task['id'],tid)
        path=f'/api/v1/worker/tasks/{tid}/export';buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w',compression=zipfile.ZIP_STORED) as archive:
            archive.writestr('config.json','{}');archive.writestr('tokenizer.json','{}');archive.writestr('model.safetensors','data');archive.writestr('llm-tron-manifest.json',json.dumps({'format':'huggingface-transformers-safetensors','base_model':'example/model','base_revision':'a'*40,'adapter_run_id':1,'adapter_attempt_id':1}))
        body=buffer.getvalue();sha=hashlib.sha256(body).hexdigest();lease=task['lease']
        self.assertEqual(self.request('POST',path+'/begin',{'lease':lease,'size':len(body),'sha256':sha},authorization='Bearer worker')[0],200)
        chunk={'lease':lease,'offset':0,'content':base64.b64encode(body).decode()}
        self.assertEqual(self.request('POST',path+'/chunk',chunk,authorization='Bearer worker')[0],200)
        self.assertEqual(self.request('POST',path+'/chunk',chunk,authorization='Bearer worker')[0],200)
        self.assertEqual(self.request('POST',path+'/finish',{'lease':lease},authorization='Bearer worker')[0],200)
        self.assertEqual(self.request('POST',f'/api/v1/worker/tasks/{tid}/update',{'lease':lease,'state':'completed','result':{'sha256':sha}},authorization='Bearer worker')[0],200)
        self.assertTrue(self.request('GET',base+'/exports')[1]['exports'][0]['complete'])
        archive=Path(self.tmp.name)/'exports'/f'{tid}.zip';self.assertEqual(archive.read_bytes(),body)
        self.assertEqual(self.request('DELETE',base+f'/exports/{tid}',{})[0],200);self.assertFalse(archive.exists())
        self.assertTrue((Path(self.tmp.name)/'artifacts'/'1'/'adapter'/'adapter_model.safetensors').exists())
        retry=self.request('POST',base+'/exports',{'run_id':1})[1]
        (Path(self.tmp.name)/'artifacts'/'1'/'adapter'/'adapter_model.safetensors').unlink()
        self.assertIsNone(self.request('POST','/api/v1/worker/tasks/claim',{'capabilities':['merged_export_v1']},authorization='Bearer worker')[1]['task'])
        failed=next(item for item in self.request('GET',base+'/exports')[1]['exports'] if item['id']==retry['id'])
        self.assertEqual(failed['state'],'failed');self.assertIn('integrity',failed['error'])
        (Path(self.tmp.name)/'artifacts'/'1'/'adapter'/'adapter_model.safetensors').write_bytes(b'adapter_model.safetensors')
        third=self.request('POST',base+'/exports',{'run_id':1})[1]['id']
        claimed=self.request('POST','/api/v1/worker/tasks/claim',{'capabilities':['merged_export_v1']},authorization='Bearer worker')[1]['task'];self.assertEqual(claimed['id'],third)
        transfer=f'/api/v1/worker/tasks/{third}/export';lease=claimed['lease']
        self.assertEqual(self.request('POST',transfer+'/begin',{'lease':lease,'size':len(body),'sha256':sha},authorization='Bearer worker')[0],200)
        self.assertEqual(self.request('POST',base+f'/exports/{third}/cancel',{})[1]['state'],'cancelling')
        self.assertEqual(self.request('POST',transfer+'/chunk',{'lease':lease,'offset':0,'content':base64.b64encode(body).decode()},authorization='Bearer worker')[0],400)
        self.assertEqual(self.request('POST',f'/api/v1/worker/tasks/{third}/update',{'lease':lease,'state':'cancelled'},authorization='Bearer worker')[1]['state'],'cancelled')
        self.assertFalse((Path(self.tmp.name)/'exports'/f'{third}.part').exists())

    def test_delete_working_example_preserves_snapshots_and_checks_revision(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Examples','task_type':'text'});base=f"/api/v1/projects/{project['id']}"
        examples=[self.request('POST',base+'/examples',{'input':f'input {i}','output':f'output {i}'})[1] for i in range(3)]
        _,version=self.request('POST',base+'/versions',{'name':'Snapshot'})
        item=examples[0];endpoint=base+f"/examples/{item['id']}"
        self.assertEqual(self.request('DELETE',endpoint,{'expected':{**item,'output':'stale'}})[0],400)
        self.assertEqual(self.request('DELETE',endpoint,{'expected':item})[0],200)
        self.assertEqual(len(self.request('GET',base+'/examples')[1]['examples']),2)
        saved=self.request('GET',base+f"/versions/{version['id']}")[1]['examples']
        self.assertEqual(len(saved),3);self.assertIn(item['id'],[row['example']['id'] for row in saved])
        self.assertEqual(self.request('DELETE',endpoint,{'expected':item})[0],404)
        self.assertGreater(self.request('POST',base+'/examples',{'input':'new','output':'new'})[1]['id'],max(x['id'] for x in examples))

    def test_human_review_excludes_only_rejections_and_preserves_snapshots(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Review','task_type':'text'}); base=f"/api/v1/projects/{project['id']}"
        examples=[]
        for n in range(6):
            _,item=self.request('POST',base+'/examples',{'input':f'question {n}','output':f'answer {n}'})
            examples.append(item)
        _,original=self.request('POST',base+'/versions',{'name':'before'})
        queue=self.request('GET',base+'/examples/review?filter=pending')[1]
        self.assertEqual(queue['counts'],{'pending':6,'approved':0,'rejected':0})
        item=queue['examples'][0]; path=base+f"/examples/review/{item['id']}"
        status,rejected=self.request('PUT',path,{'verdict':'rejected','expected':item})
        self.assertEqual((status,rejected['human_verdict'],rejected['review_state']),(200,'rejected','needs-review'))
        self.assertEqual(self.request('PUT',path,{'verdict':'approved','expected':item})[0],400)
        _,snapshot=self.request('POST',base+'/versions',{'name':'after'})
        old=self.request('GET',base+f"/versions/{original['id']}")[1]['examples']
        new=self.request('GET',base+f"/versions/{snapshot['id']}")[1]['examples']
        self.assertEqual(len(old),6);self.assertEqual(len(new),5)
        self.assertNotIn(item['id'],[x['example']['id'] for x in new])
        self.assertTrue(any(x['example']['human_verdict']=='' for x in new))
        changed={k:rejected[k] for k in ('input','output','label_origin','review_state','group_key')};changed['output']='corrected answer'
        _,edited=self.request('PUT',base+f"/examples/{item['id']}",changed)
        self.assertEqual(edited['human_verdict'],'rejected')
        status,approved=self.request('PUT',path,{'verdict':'approved','expected':edited})
        self.assertEqual((status,approved['human_verdict'],approved['review_state']),(200,'approved','reviewed'))
        status,undone=self.request('PUT',path,{'verdict':'rejected','expected':approved})
        self.assertEqual((status,undone['human_verdict']),(200,'rejected'))
        _,approved=self.request('PUT',path,{'verdict':'approved','expected':undone})
        changed={k:approved[k] for k in ('input','output','label_origin','review_state','group_key')};changed['input']='new wording'
        _,edited=self.request('PUT',base+f"/examples/{item['id']}",changed)
        self.assertEqual((edited['human_verdict'],edited['review_state']),('','unreviewed'))
        _,final=self.request('POST',base+'/versions',{'name':'restored'})
        final_examples=self.request('GET',base+f"/versions/{final['id']}")[1]['examples']
        self.assertIn(item['id'],[x['example']['id'] for x in final_examples])

    def test_preserved_split_version_excludes_rejected_but_keeps_unreviewed(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Preserved review','task_type':'text'}); pid=project['id'];base=f'/api/v1/projects/{pid}'
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            db.execute("INSERT INTO project_context(project_id,details,system_prompt,output_schema,split_policy) VALUES (?,'{}','','{}','preserve_text')",(pid,))
            for i,split in enumerate(('train','train','valid','valid'),1):
                eid=db.execute("INSERT INTO examples(project_id,input,output,label_origin,review_state,human_verdict) VALUES (?,?,?,'imported','unreviewed',?)",(pid,f'unique input {i}',f'output {i}','rejected' if i==1 else '')).lastrowid
                db.execute('INSERT INTO example_sources(example_id,source_id,original_split,source_record) VALUES (?,?,?,?)',(eid,str(i),split,'{}'))
        status,version=self.request('POST',base+'/versions',{'name':'snapshot'})
        self.assertEqual(status,201)
        rows=self.request('GET',base+f"/versions/{version['id']}")[1]['examples']
        self.assertEqual(len(rows),3);self.assertTrue(all(r['example']['human_verdict']=='' for r in rows))

    def test_estimate_and_suggestion_require_matching_provenance(self):
        import hashlib
        _,project=self.request('POST','/api/v1/projects',{'name':'Matching','task_type':'text'})
        base=f"/api/v1/projects/{project['id']}"
        revision='a'*40
        config={'steps':100,'model_revision':revision,'batch_size':2,'gradient_accumulation_steps':4,
                'max_seq_length':1024,'prompt_sha256':hashlib.sha256(b'').hexdigest(),
                'learning_rate':0.0001,'checkpoint_policy':'best_latest'}
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db)
            db.execute("INSERT INTO versions(id,project_id,name,seed,sha256) VALUES (1,?,'v','42','hash')",(project['id'],))
            for name,values,loss in [('match',config,1.0),('different batch',{**config,'batch_size':4},.2),('different prompt',{**config,'prompt_sha256':'different'},.1)]:
                rid=db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,1,?,'example/model',?,'completed')",(project['id'],name,json.dumps(values))).lastrowid
                aid=db.execute("INSERT INTO job_attempts(run_id,lease_hash,state,created_at,updated_at) VALUES (?,'hash','completed',datetime('now','-100 seconds'),datetime('now'))",(rid,)).lastrowid
                db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(aid,json.dumps({'event':'checkpoint','step':10,'validation_loss':loss})))
                db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(aid,json.dumps({'status':'completed','completed_steps':10})))
        query=f'?model=example%2Fmodel&revision={revision}&version_id=1&batch_size=2&accumulation=4&sequence=1024'
        status,data=self.request('GET',base+'/training-estimate'+query)
        self.assertEqual(status,200); self.assertTrue(data['matched_settings'])
        self.assertEqual(data['samples'],1); self.assertEqual(data['suggestion']['validation_loss'],1.0)
        self.assertEqual(data['suggestion']['learning_rate'],0.0001)
        self.assertIsNone(self.request('GET',base+'/training-estimate'+query.replace('sequence=1024','sequence=2048'))[1]['suggestion'])

    def test_study_timing_uses_matching_completed_and_pruned_attempts(self):
        import hashlib
        from llmtron import optimization
        _,project=self.request('POST','/api/v1/projects',{'name':'Study timing','task_type':'text'}); pid=project['id']
        revision='a'*40
        config={'model_revision':revision,'batch_size':2,'gradient_accumulation_steps':4,'max_seq_length':1024,'steps':100,'prompt_sha256':hashlib.sha256(b'').hexdigest()}
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db);optimization.install(db)
            vid=db.execute("INSERT INTO versions(project_id,name,seed,sha256) VALUES (?,'v','42','hash')",(pid,)).lastrowid
            source=db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,?,'source','example/model',?,'draft')",(pid,vid,json.dumps(config))).lastrowid
            sid=db.execute("INSERT INTO optimization_studies(project_id,source_run_id,name,search_space,trial_limit,state) VALUES (?,?,'study','{}',10,'completed')",(pid,source)).lastrowid
            for number,state,pruned,seconds,batch in [(1,'completed',None,120,2),(2,'cancelled',25,60,2),(3,'cancelled',35,90,2),(4,'cancelled',None,300,2),(5,'completed',None,600,4)]:
                runstate='completed' if state=='completed' else 'cancelled'
                rid=db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,?,?,'example/model',?,?)",(pid,vid,f'trial {number}',json.dumps({**config,'batch_size':batch}),runstate)).lastrowid
                db.execute('INSERT INTO optimization_trials(study_id,number,run_id,params,pruned_at_step) VALUES (?,?,?,\'{}\',?)',(sid,number,rid,pruned))
                db.execute("INSERT INTO job_attempts(run_id,lease_hash,state,created_at,updated_at) VALUES (?,'hash',?,datetime('now',?),datetime('now'))",(rid,state,f'-{seconds} seconds'))
        query=f'?model=example%2Fmodel&revision={revision}&version_id={vid}&batch_size=2&accumulation=4&sequence=1024&planned_steps=100'
        data=self.request('GET',f'/api/v1/projects/{pid}/training-estimate'+query)[1]
        self.assertEqual(data['study_timing']['attempts'],3)
        self.assertEqual(data['study_timing']['completed'],1)
        self.assertAlmostEqual(data['study_timing']['seconds_per_attempt'],90,places=1)
        self.assertIsNone(self.request('GET',f'/api/v1/projects/{pid}/training-estimate'+query.replace('sequence=1024','sequence=2048'))[1]['study_timing'])
        self.assertIsNone(self.request('GET',f'/api/v1/projects/{pid}/training-estimate'+query.replace('planned_steps=100','planned_steps=1000'))[1]['study_timing'])

    def test_study_timing_falls_back_to_completed_run_throughput(self):
        import hashlib
        _,project=self.request('POST','/api/v1/projects',{'name':'Run timing','task_type':'text'}); pid=project['id']; revision='a'*40
        config={'steps':100,'model_revision':revision,'batch_size':2,'gradient_accumulation_steps':4,'max_seq_length':1024,'prompt_sha256':hashlib.sha256(b'').hexdigest()}
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            jobs.install(db)
            vid=db.execute("INSERT INTO versions(project_id,name,seed,sha256) VALUES (?,'v','42','hash')",(pid,)).lastrowid
            for i in range(3):
                rid=db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,?,?,'example/model',?,'completed')",(pid,vid,f'run {i}',json.dumps(config))).lastrowid
                db.execute("INSERT INTO job_attempts(run_id,lease_hash,state,created_at,updated_at) VALUES (?,'hash','completed',datetime('now','-100 seconds'),datetime('now'))",(rid,))
        query=f'?model=example%2Fmodel&revision={revision}&version_id={vid}&batch_size=2&accumulation=4&sequence=1024&planned_steps=200'
        timing=self.request('GET',f'/api/v1/projects/{pid}/training-estimate'+query)[1]['study_timing']
        self.assertEqual((timing['source'],timing['attempts']),('step_rate',3))
        self.assertAlmostEqual(timing['seconds_per_attempt'],200,places=1)

    def test_auto_training_requires_capable_worker(self):
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker','LLM_TRON_TRAINING_ENABLED':'1'}):
            _,project=self.request('POST','/api/v1/projects',{'name':'Automatic','task_type':'text'})
            base=f"/api/v1/projects/{project['id']}"
            for n in range(10): self.request('POST',base+'/examples',{'input':f'input {n}','output':'output'})
            _,version=self.request('POST',base+'/versions',{'name':'snapshot'})
            config={'settings_version':2,'budget_mode':'steps','epochs':3,'steps':10,'batch_size':2,
                    'gradient_accumulation_steps':4,'lora_rank':8,'lora_alpha':16,'lora_dropout':.05,
                    'learning_rate':.0001,'scheduler':'cosine','warmup_ratio':.05,'weight_decay':.01,
                    'eval_interval':2,'checkpoint_policy':'best_latest','auto_batch_size':True,
                    'early_stopping_patience':3,'early_stopping_min_delta':.01}
            payload={'name':'auto','base_model':'HuggingFaceTB/SmolLM2-135M-Instruct','version_id':version['id'],'config':config}
            status,run=self.request('POST',base+'/runs',payload);self.assertEqual(status,201)
            self.assertEqual(json.loads(run['config'])['worker_capability'],'auto_training_v1')
            self.assertEqual(self.request('POST',base+f"/runs/{run['id']}/queue",{})[0],200)
            auth='Bearer worker';claim='/api/v1/worker/jobs/claim'
            self.assertIsNone(self.request('POST',claim,{'capabilities':['advanced_training_v1']},authorization=auth)[1]['job'])
            job=self.request('POST',claim,{'capabilities':['auto_training_v1']},authorization=auth)[1]['job']
            self.assertTrue(job['settings']['auto_batch_size']);self.assertEqual(job['settings']['early_stopping_patience'],3)

    def test_attention_selection_requires_capable_worker(self):
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker','LLM_TRON_TRAINING_ENABLED':'1'}):
            _,project=self.request('POST','/api/v1/projects',{'name':'Attention','task_type':'text'})
            base=f"/api/v1/projects/{project['id']}"
            for n in range(10): self.request('POST',base+'/examples',{'input':f'input {n}','output':'output'})
            _,version=self.request('POST',base+'/versions',{'name':'snapshot'})
            payload={'name':'auto attention','base_model':'HuggingFaceTB/SmolLM2-135M-Instruct','version_id':version['id'],
                     'config':{'settings_version':2,'attention_implementation':'auto'}}
            status,run=self.request('POST',base+'/runs',payload)
            self.assertEqual(status,201)
            self.assertEqual(json.loads(run['config'])['worker_capability'],'attention_backend_v1')
            self.assertEqual(self.request('POST',base+f"/runs/{run['id']}/queue",{})[0],200)
            claim='/api/v1/worker/jobs/claim'; auth='Bearer worker'
            self.assertIsNone(self.request('POST',claim,{'capabilities':['auto_sequence_v1']},authorization=auth)[1]['job'])
            job=self.request('POST',claim,{'capabilities':['attention_backend_v1']},authorization=auth)[1]['job']
            self.assertEqual(job['settings']['attention_implementation'],'auto')

    def test_l1_study_requires_updated_worker(self):
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker','LLM_TRON_TRAINING_ENABLED':'1'}):
            _,project=self.request('POST','/api/v1/projects',{'name':'L1','task_type':'text'})
            base=f"/api/v1/projects/{project['id']}"
            for n in range(10): self.request('POST',base+'/examples',{'input':f'input {n}','output':'output'})
            _,version=self.request('POST',base+'/versions',{'name':'snapshot'})
            config={'settings_version':2,'steps':10,'lora_rank':8,'learning_rate':.0001,'l1_regularization':0}
            payload={'name':'l1 search','base_model':'HuggingFaceTB/SmolLM2-135M-Instruct','version_id':version['id'],
                     'config':config,'optimization':{'trial_limit':2,'sampler':'tpe','exploration_rate':.2,'space':{'l1_regularization':[0,.0001],'l2_regularization':[0,.0001]}}}
            status,group=self.request('POST',base+'/runs',payload)
            self.assertEqual(status,201); sid=group['study']['id']
            self.assertEqual(group['study']['exploration_rate'],.2)
            self.assertEqual(self.request('POST',base+f'/optimizations/{sid}/start',{})[0],200)
            auth='Bearer worker';claim='/api/v1/worker/jobs/claim'
            self.assertIsNone(self.request('POST',claim,{'capabilities':['auto_sequence_v1']},authorization=auth)[1]['job'])
            job=self.request('POST',claim,{'capabilities':['adapter_regularization_v1']},authorization=auth)[1]['job']
            self.assertIsNotNone(job)
            self.assertGreaterEqual(job['settings']['l1_regularization'],0)
            self.assertLessEqual(job['settings']['l1_regularization'],.0001)
            self.assertTrue(0<=job['settings']['l2_regularization']<=.0001)

    def test_advanced_run_is_capability_gated_and_prunes_only_its_old_checkpoints(self):
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker','LLM_TRON_TRAINING_ENABLED':'1'}):
            _,project=self.request('POST','/api/v1/projects',{'name':'Advanced','task_type':'text'})
            base=f"/api/v1/projects/{project['id']}"
            for n in range(10): self.request('POST',base+'/examples',{'input':f'input {n}','output':'output'})
            _,version=self.request('POST',base+'/versions',{'name':'snapshot'})
            _,listed=self.request('GET',base+'/versions')
            train_count=next(v['train_count'] for v in listed['versions'] if v['id']==version['id'])
            config={'settings_version':2,'budget_mode':'epochs','epochs':3,'steps':10,'batch_size':2,
                    'gradient_accumulation_steps':4,'lora_rank':8,'lora_alpha':16,'lora_dropout':.05,
                    'learning_rate':.0001,'scheduler':'cosine','warmup_ratio':.05,'weight_decay':.01,
                    'eval_interval':2,'checkpoint_policy':'best_latest'}
            payload={'name':'advanced','base_model':'HuggingFaceTB/SmolLM2-135M-Instruct','version_id':version['id'],'config':config}
            status,run=self.request('POST',base+'/runs',payload)
            self.assertEqual(status,201)
            saved=json.loads(run['config'])
            self.assertEqual(saved['steps'],3*((train_count+7)//8))
            self.assertEqual(saved['worker_capability'],'advanced_training_v1')
            self.assertEqual(self.request('POST',base+f"/runs/{run['id']}/queue",{})[0],200)
            auth='Bearer worker'; claim='/api/v1/worker/jobs/claim'
            self.assertIsNone(self.request('POST',claim,{'capabilities':['dynamic_model_v1']},authorization=auth)[1]['job'])
            job=self.request('POST',claim,{'capabilities':['dynamic_model_v1','advanced_training_v1']},authorization=auth)[1]['job']
            self.assertEqual(job['settings']['batch_size'],2)
            worker=f"/api/v1/worker/jobs/{job['attempt_id']}"; lease=job['lease']
            self.assertEqual(self.request('POST',worker+'/update',{'lease':lease,'state':'running'},authorization=auth)[0],200)
            for step in (2,4,6):
                for filename in ('adapter_config.json','adapter_model.safetensors'):
                    artifact={'lease':lease,'name':f'checkpoint-{step}/{filename}','content':base64.b64encode(f'{step}-{filename}'.encode()).decode()}
                    self.assertEqual(self.request('POST',worker+'/artifact',artifact,authorization=auth)[0],200)
            self.assertEqual(self.request('POST',worker+'/prune',{'lease':lease,'keep':['checkpoint-2','checkpoint-9']},authorization=auth)[0],400)
            retained=Path(self.tmp.name)/'artifacts'/str(job['attempt_id'])/'checkpoint-2'/'adapter_config.json'
            original=retained.read_bytes(); retained.write_bytes(b'corrupted')
            self.assertEqual(self.request('POST',worker+'/prune',{'lease':lease,'keep':['checkpoint-2','checkpoint-6']},authorization=auth)[0],400)
            retained.write_bytes(original)
            status,_=self.request('POST',worker+'/prune',{'lease':lease,'keep':['checkpoint-2','checkpoint-6']},authorization=auth)
            self.assertEqual(status,200)
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                names=[r['name'] for r in db.execute('SELECT name FROM job_artifacts WHERE attempt_id=?',(job['attempt_id'],))]
                self.assertEqual(len(names),4)
                self.assertTrue(all(n.startswith(('checkpoint-2/','checkpoint-6/')) for n in names))
            self.assertFalse((Path(self.tmp.name)/'artifacts'/str(job['attempt_id'])/'checkpoint-4'/'adapter_config.json').exists())
            self.assertEqual(self.request('POST',worker+'/prune',{'lease':lease,'keep':['checkpoint-2','checkpoint-6']},authorization=auth)[0],200)

    def test_inline_edit_conflict_and_snapshot_immutability(self):
        _, project=self.request('POST','/api/v1/projects',{'name':'Edits','task_type':'text'})
        base=f"/api/v1/projects/{project['id']}"
        for n in range(4): self.request('POST',base+'/examples',{'input':f'input {n}','output':'original'})
        _, version=self.request('POST',base+'/versions',{'name':'snapshot'})
        example=self.request('GET',base+'/examples')[1]['examples'][0]
        expected={k:example[k] for k in ('input','output','label_origin','review_state','group_key')}
        status,updated=self.request('PUT',base+f"/examples/{example['id']}",{**expected,'output':'new','expected':expected})
        self.assertEqual(status,200);self.assertEqual(updated['output'],'new')
        self.assertEqual(self.request('PUT',base+f"/examples/{example['id']}",{**expected,'output':'stale','expected':expected})[0],400)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            row=db.execute('SELECT snapshot FROM version_examples WHERE version_id=? AND example_id=?',(version['id'],example['id'])).fetchone()
            self.assertEqual(json.loads(row['snapshot'])['output'],'original')

    def test_project_groups_preserve_subprojects(self):
        _, sub = self.request('POST','/api/v1/projects',{'name':'Existing','task_type':'text'})
        _, group = self.request('POST','/api/v1/project-groups',{'name':'Recipes','description':'Related tasks'})
        self.assertEqual(self.request('PUT',f"/api/v1/project-groups/{group['id']}",{'name':'Recipes updated','description':'Tasks'})[0],200)
        self.assertEqual(self.request('PUT',f"/api/v1/projects/{sub['id']}/group",{'group_id':group['id']})[0],200)
        status, fetched = self.request('GET',f"/api/v1/projects/{sub['id']}")
        self.assertEqual(fetched['group_id'],group['id'])
        self.assertEqual(self.request('DELETE',f"/api/v1/project-groups/{group['id']}")[0],400)
        self.assertEqual(self.request('PUT',f"/api/v1/projects/{sub['id']}/group",{'group_id':99999})[0],400)
        self.assertEqual(self.request('PUT',f"/api/v1/projects/{sub['id']}/group",{'group_id':None})[0],200)
        self.assertEqual(self.request('DELETE',f"/api/v1/project-groups/{group['id']}")[0],200)
        self.assertEqual(self.request('GET',f"/api/v1/projects/{sub['id']}")[0],200)

    def test_create_and_retrieve_persisted_project(self):
        status, project = self.request('POST', '/api/v1/projects', {'name': '  Recipes ', 'description': 'Organize food', 'task_type': 'text'})
        self.assertEqual(status, 201)
        self.assertEqual(project['name'], 'Recipes')
        status, result = self.request('GET', '/api/v1/projects')
        self.assertEqual(status, 200)
        self.assertEqual(result['projects'], [project])

    def test_project_removal_preserves_data_and_blocks_active_work(self):
        _, project = self.request('POST','/api/v1/projects',{'name':'Removal','task_type':'text'})
        pid=project['id']
        self.request('POST',f'/api/v1/projects/{pid}/examples',{'input':'example','output':'answer'})
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            from llmtron import tasks, jobs
            tasks.install(db)
            db.execute("INSERT INTO worker_tasks(project_id,kind,payload,state) VALUES (?,'playground','{}','queued')",(pid,))
        self.assertEqual(self.request('DELETE',f'/api/v1/projects/{pid}')[0],400)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            db.execute("UPDATE worker_tasks SET state='completed' WHERE project_id=?",(pid,))
        self.assertEqual(self.request('DELETE',f'/api/v1/projects/{pid}')[0],200)
        self.assertEqual(self.request('GET',f'/api/v1/projects/{pid}')[0],404)
        self.assertEqual(self.request('GET','/api/v1/projects')[1]['projects'],[])
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            self.assertEqual(db.execute('SELECT count(*) FROM examples WHERE project_id=?',(pid,)).fetchone()[0],1)

    def test_prompt_versions_are_immutable_and_copied_to_drafts(self):
        _, project = self.request('POST', '/api/v1/projects', {'name': 'Prompts', 'task_type': 'text'})
        pid = project['id']
        with database(Path(self.tmp.name) / 'data.sqlite3') as db:
            db.execute("INSERT INTO project_context(project_id,details,system_prompt,output_schema,split_policy) VALUES (?,'{}','original','{}','preserve')", (pid,))
            vid = db.execute("INSERT INTO versions(project_id,name,seed,sha256) VALUES (?,'v','42','hash')", (pid,)).lastrowid
        status, prompt = self.request('POST', f'/api/v1/projects/{pid}/prompts', {'name':'revision', 'content':'new instructions'})
        self.assertEqual(status, 201)
        status, run = self.request('POST', f'/api/v1/projects/{pid}/runs', {'name':'test','base_model':'model','version_id':vid,'config':{'prompt_id':prompt['id'],'steps':25,'lora_rank':4,'learning_rate':0.0002,'seed':7,'max_seq_length':2048}})
        self.assertEqual(status, 201)
        config=json.loads(run['config'])
        self.assertEqual((config['system_prompt'],config['steps'],config['lora_rank'],config['lora_alpha'],config['seed'],config['max_seq_length']), ('new instructions',25,4,8,7,2048))
        self.assertEqual(self.request('POST', f'/api/v1/projects/{pid}/runs', {'name':'bad','base_model':'model','version_id':vid,'config':{'steps':0}})[0], 400)
        self.assertEqual(self.request('GET',f'/api/v1/projects/{pid}/context')[1]['context']['system_prompt'],'original')

    def test_playground_task_is_claimed_only_by_authenticated_worker(self):
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker', 'LLM_TRON_TRAINING_ENABLED':'1'}):
            _, project=self.request('POST','/api/v1/projects',{'name':'Tasks','task_type':'text'})
            pid=project['id']; models=self.request('GET','/api/v1/models')[1]['models']; mid=models[0]['id']
            url=f'/api/v1/projects/{pid}/tasks'
            status,task=self.request('POST',url,{'kind':'playground','model_id':mid,'input':'Hello'})
            self.assertEqual(status,201)
            self.assertEqual(self.request('POST','/api/v1/worker/tasks/claim',{},authorization='Bearer wrong')[0],401)
            status,claimed=self.request('POST','/api/v1/worker/tasks/claim',{},authorization='Bearer worker')
            self.assertEqual(status,200); claimed=claimed['task'];self.assertEqual(claimed['id'],task['id'])
            update=f"/api/v1/worker/tasks/{task['id']}/update"
            self.assertEqual(self.request('POST',update,{'lease':'wrong','state':'completed','result':{}},authorization='Bearer worker')[0],403)
            self.assertEqual(self.request('POST',update,{'lease':claimed['lease'],'state':'running','progress':{'completed':2,'total':10}},authorization='Bearer worker')[0],200)
            activity=self.request('GET','/api/v1/capabilities')[1]['worker']['activity']
            self.assertEqual(json.loads(activity['progress']),{'completed':2,'total':10})
            self.assertEqual(self.request('POST',update,{'lease':claimed['lease'],'state':'completed','result':{'output':'Hi'}},authorization='Bearer worker')[0],200)
            data=self.request('GET',url+'/'+str(task['id']))[1]
            self.assertEqual(json.loads(data['result'])['output'],'Hi')

    def test_standalone_evaluation_uses_validation_only(self):
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker', 'LLM_TRON_TRAINING_ENABLED':'1'}):
            _,project=self.request('POST','/api/v1/projects',{'name':'Evaluation','task_type':'text'});pid=project['id']
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                vid=db.execute("INSERT INTO versions(project_id,name,seed,sha256) VALUES (?,'v','42','hash')",(pid,)).lastrowid
                for i,split in enumerate(('train','valid','test'),1):
                    db.execute('INSERT INTO version_examples VALUES (?,?,?,?)',(vid,i,split,canonical({'id':i,'input':split,'output':split})))
            mid=self.request('GET','/api/v1/models')[1]['models'][0]['id']
            status,_=self.request('POST',f'/api/v1/projects/{pid}/tasks',{'kind':'evaluation','model_id':mid,'version_id':vid,'samples':8},admin='admin');self.assertEqual(status,201)
            job=self.request('POST','/api/v1/worker/tasks/claim',{},authorization='Bearer worker')[1]['task']
            self.assertEqual([x['input'] for x in job['payload']['examples']],['valid'])

    def test_project_validator_autosaves_incomplete_graph_and_detects_conflicts(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Validator','task_type':'text'})
        _,other=self.request('POST','/api/v1/projects',{'name':'Other','task_type':'text'})
        path=f"/api/v1/projects/{project['id']}/validator"
        self.assertEqual(self.request('GET',path)[1],{'definition':{'graph':1,'steps':[],'edges':[]},'revision':0})
        draft={'graph':1,'source':{'x':-315,'y':220},'steps':[{'id':'n1','name':'','kind':'expression','x':12,'y':18,'expression':'','requires_json':False}], 'edges':[]}
        self.assertEqual(self.request('PUT',path,{'revision':0,'definition':draft})[1]['revision'],1)
        self.assertEqual(self.request('GET',path)[1],{'definition':draft,'revision':1})
        self.assertEqual(self.request('PUT',path,{'revision':1,'definition':{**draft,'source':{'x':-5001,'y':0}}})[0],400)
        self.assertEqual(self.request('PUT',path,{'revision':0,'definition':draft})[0],409)
        self.assertEqual(self.request('GET',f"/api/v1/projects/{other['id']}/validator")[1]['revision'],0)
        self.assertEqual(self.request('PUT',path,{'revision':1,'definition':{**draft,'edges':[{'from':'missing','to':'n1','when':'always'}]}})[0],400)
        self.assertEqual(self.request('PUT',path,{'revision':1,'definition':{'graph':1,'steps':[],'edges':[]}})[1]['revision'],2)

    def test_validator_authentication_configuration_round_trips_without_secrets(self):
        from llmtron import validators
        graph={'graph':1,'steps':[{'id':'remote','name':'Custom','kind':'api','x':0,'y':0,'api_url':'http://localhost:8000','api_method':'POST','api_body':'{}','api_expression':'true','auth_mode':'bearer'},{'id':'result','name':'Result','kind':'result','x':300,'y':0}],'edges':[{'from':'source','to':'remote','when':'always'},{'from':'remote','to':'result','when':'always'}]}
        self.assertEqual(validators.validate_definition(graph)['steps'][0]['auth_mode'],'bearer')
        validators.validate_draft(graph)
        bad={**graph,'steps':[{**graph['steps'][0],'auth_mode':'token secret'},graph['steps'][1]]}
        with self.assertRaises(ValueError): validators.validate_draft(bad)
        with self.assertRaises(ValueError): validators.validate_definition(bad)
        cloud={**graph,'steps':[{**graph['steps'][0],'api_provider':'openai'},graph['steps'][1]]}
        with self.assertRaises(ValueError): validators.validate_draft(cloud)

    def test_shared_validator_library_round_trip_and_conflicts(self):
        graph={'graph':1,'source':{'x':40,'y':160},'steps':[{'id':'check','kind':'regex','name':'Check','pattern':'','flags':'i','x':300,'y':160}], 'edges':[]}
        base='/api/v1/validator-library'
        self.assertEqual(self.request('POST',base+'/validate',{'definition':graph})[1]['definition'],graph)
        self.assertEqual(self.request('POST',base+'/validate',{'definition':{**graph,'steps':[{**graph['steps'][0],'pattern':None}]}})[0],400)
        incomplete={**graph,'steps':[{k:v for k,v in graph['steps'][0].items() if k!='pattern'}]}
        self.assertEqual(self.request('POST',base,{'name':'Bad','definition':incomplete})[0],400)
        status,saved=self.request('POST',base,{'name':' Recipe validator ','definition':graph});self.assertEqual(status,201)
        item=base+'/'+str(saved['id']);listing=self.request('GET',base)[1]['graphs'];self.assertEqual(listing[0]['name'],'Recipe validator');self.assertNotIn('definition',listing[0])
        self.assertEqual(self.request('GET',item)[1]['definition'],graph)
        updated={**graph,'steps':[{**graph['steps'][0],'pattern':'flour'}]}
        self.assertEqual(self.request('PUT',item,{'name':'New name','definition':updated,'revision':1})[1]['revision'],2)
        self.assertEqual(self.request('PUT',item,{'name':'Stale','definition':graph,'revision':1})[0],409)
        self.assertEqual(self.request('DELETE',item,{'revision':1})[0],409)
        self.assertEqual(self.request('GET',item)[1]['definition'],updated)
        self.assertEqual(self.request('DELETE',item,{'revision':2})[0],200)
        self.assertEqual(self.request('GET',item)[0],404)

    @patch.dict(os.environ, {'LLM_TRON_TRAINING_ENABLED':'1'})
    def test_checkpoint_validator_is_frozen_and_requires_worker_capability(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Graph check','task_type':'text'});pid=project['id'];base=f'/api/v1/projects/{pid}'
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            db.execute("INSERT INTO versions(id,project_id,name,seed,sha256) VALUES (1,?,'v','1','dataset')",(pid,))
            for index,split in enumerate(('train','valid'),1):
                db.execute('INSERT INTO version_examples(version_id,example_id,split,snapshot) VALUES (1,?,?,?)',(index,split,json.dumps({'id':index,'input':'question','output':'answer'})))
        graph={'graph':1,'steps':[{'id':'check','kind':'regex','name':'Check','pattern':'ok','flags':'i','x':300,'y':0},{'id':'result','kind':'result','name':'Result','x':600,'y':0}], 'edges':[{'from':'source','to':'check','when':'always'},{'from':'check','to':'result','when':'always'}]}
        self.assertEqual(self.request('PUT',base+'/validator',{'revision':0,'definition':graph})[0],200)
        payload={'name':'run','base_model':'HuggingFaceTB/SmolLM2-135M-Instruct','version_id':1,'config':{'settings_version':2,'checkpoint_validation':{'samples':2,'every':1}}}
        status,run=self.request('POST',base+'/runs',payload);self.assertEqual(status,201);config=json.loads(run['config']);self.assertEqual(config['checkpoint_validation']['definition'],graph);self.assertEqual(config['worker_capability'],'checkpoint_validator_v1')
        changed={**graph,'steps':[{**graph['steps'][0],'pattern':'changed'},graph['steps'][1]]}
        self.assertEqual(self.request('PUT',base+'/validator',{'revision':1,'definition':changed})[0],200)
        self.assertEqual(self.request('POST',base+f"/runs/{run['id']}/queue",{})[0],200)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            self.assertIsNone(jobs.claim_next(db,['advanced_training_v1']));db.commit()
            claim=jobs.claim_next(db,['checkpoint_validator_v1']);self.assertEqual(claim['checkpoint_validation']['definition'],graph)
            db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(claim['attempt_id'],json.dumps({'event':'validator_checkpoint','step':60,'counts':{'pass':1}})))
            db.executemany("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",[(claim['attempt_id'],json.dumps({'step':i,'loss':1.0})) for i in range(201)])
        detail=self.request('GET',base+f"/runs/{run['id']}")[1];self.assertEqual(len(detail['events']),200);self.assertEqual(len(detail['validator_events']),1)
        self.assertEqual(self.request('POST',base+'/runs',{**payload,'config':{'settings_version':2,'checkpoint_validation':{'samples':0,'every':1}}})[0],400)

    def test_project_validator_preserves_legacy_chains(self):
        _,project=self.request('POST','/api/v1/projects',{'name':'Validator','task_type':'text'})
        base=f"/api/v1/projects/{project['id']}"
        definition={'steps':[{'id':'one','name':'JSON','kind':'parse_json'}]}
        _,legacy=self.request('POST',base+'/validators',{'name':'Old','definition':definition})
        self.assertEqual(self.request('GET',base+'/validator')[1],{'definition':definition,'revision':0})
        empty={'graph':1,'steps':[],'edges':[]}
        self.assertEqual(self.request('PUT',base+'/validator',{'revision':0,'definition':empty})[0],200)
        self.assertEqual(self.request('GET',base+'/validator')[1]['definition'],empty)
        self.assertEqual(self.request('GET',base+f"/validators/{legacy['id']}/versions/1")[1]['definition'],definition)

    def test_versioned_validator_chains_analyses_and_blind_judgments(self):
        from llmtron import tasks
        import hashlib
        _,project=self.request('POST','/api/v1/projects',{'name':'Validators','task_type':'text'});pid=project['id'];base=f'/api/v1/projects/{pid}'
        _,other=self.request('POST','/api/v1/projects',{'name':'Other','task_type':'text'})
        output={'base_aggregate':{'examples':1},'examples':[{'example_id':7,'input':'input','reference':'reference','output':'{"title":"a"}','base':{'output':'bad'}}]}
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            tasks.install(db)
            task_id=tasks.next_task_id(db)
            db.execute("INSERT INTO worker_tasks(id,project_id,kind,payload,state,result) VALUES (?,?,'evaluation','{}','completed',?)",(task_id,pid,canonical(output)))
        chain={'steps':[{'id':'parse','name':'JSON','kind':'parse_json'},{'id':'title','name':'Title','kind':'required','path':'title'}]}
        status,saved=self.request('POST',base+'/validators',{'name':'Recipes','definition':chain})
        self.assertEqual((status,saved['version']),(201,1));cid=saved['id']
        status,first=self.request('GET',base+f'/validators/{cid}/versions/1')
        self.assertEqual(first['definition'],chain)
        modified={'steps':[{'id':'js','name':'Custom','kind':'expression','expression':'true','requires_json':False}]}
        self.assertEqual(self.request('POST',base+f'/validators/{cid}',{'name':'Recipes','definition':modified,'expected_version':0})[0],400)
        self.assertEqual(self.request('POST',base+f'/validators/{cid}',{'name':'Recipes','definition':modified,'expected_version':1})[1]['version'],2)
        self.assertEqual(self.request('GET',base+f'/validators/{cid}/versions/1')[1]['definition'],chain)
        self.assertEqual(self.request('GET',f"/api/v1/projects/{other['id']}/validators/{cid}/versions/1")[0],404)
        details=self.request('GET',base+f'/tasks/{task_id}')[1];result_hash=details['result_hash']
        self.assertEqual(result_hash,hashlib.sha256(canonical(output).encode()).hexdigest())
        results=[{'example_id':7,'adapter':[{'id':'parse','status':'pass','message':'Valid JSON'},{'id':'title','status':'pass','message':'Present'}],'base':[{'id':'parse','status':'fail','message':'Invalid JSON'},{'id':'title','status':'skipped','message':'Requires JSON'}]}]
        analyses=base+f'/tasks/{task_id}/validator-analyses'
        payload={'name':'First analysis','definition':chain,'results':results,'result_hash':result_hash}
        self.assertEqual(self.request('POST',analyses,{**payload,'result_hash':'stale'})[0],400)
        self.assertEqual(self.request('POST',analyses,{**payload,'results':[]})[0],400)
        status,snapshot=self.request('POST',analyses,payload);self.assertEqual(status,201)
        self.assertEqual(self.request('GET',analyses+f"/{snapshot['id']}")[1]['results'],results)
        self.assertEqual(self.request('GET',analyses+f"/{snapshot['id']}")[1]['definition'],chain)
        self.assertEqual(self.request('GET',analyses+f"/{snapshot['id']}")[1]['engine_version'],'llmtron-validator-v1/quickjs-0.31.0')
        self.assertEqual(self.request('DELETE',base+f'/validators/{cid}')[0],200)
        self.assertEqual(self.request('GET',analyses+f"/{snapshot['id']}")[1]['definition'],chain)
        self.assertEqual(self.request('DELETE',analyses+f"/{snapshot['id']}")[0],200)
        self.assertEqual(self.request('GET',analyses+f"/{snapshot['id']}")[0],404)
        self.assertEqual(self.request('POST',analyses,payload)[0],201)
        judgments=base+f'/tasks/{task_id}/judgments'
        self.assertEqual(self.request('PUT',judgments+'/7',{'choice':'adapter','result_hash':'stale'})[0],400)
        self.assertEqual(self.request('PUT',judgments+'/8',{'choice':'adapter','result_hash':result_hash})[0],400)
        self.assertEqual(self.request('PUT',judgments+'/7',{'choice':'adapter','result_hash':result_hash})[0],200)
        self.assertEqual(self.request('GET',judgments)[1]['judgments'][0]['choice'],'adapter')
        self.assertEqual(self.request('PUT',judgments+'/7',{'choice':'both_good','result_hash':result_hash})[0],200)
        self.assertEqual(self.request('GET',judgments)[1]['judgments'][0]['choice'],'both_good')
        self.assertEqual(self.request('DELETE',base+f'/tasks/{task_id}')[0],200)
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            self.assertEqual(db.execute('SELECT count(*) FROM validator_analyses').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM evaluation_judgments').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM validator_chain_versions').fetchone()[0],0)

    def test_evaluation_cancellation_and_removal_are_safe(self):
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker', 'LLM_TRON_TRAINING_ENABLED':'1'}):
            _,project=self.request('POST','/api/v1/projects',{'name':'Tasks','task_type':'text'});pid=project['id']
            mid=self.request('GET','/api/v1/models')[1]['models'][0]['id'];base=f'/api/v1/projects/{pid}/tasks'
            _,created=self.request('POST',base,{'kind':'playground','model_id':mid,'input':'hi'});tid=created['id']
            job=self.request('POST','/api/v1/worker/tasks/claim',{},authorization='Bearer worker')[1]['task']
            self.assertEqual(self.request('DELETE',f'{base}/{tid}')[0],400)
            self.assertEqual(self.request('POST',f'{base}/{tid}/cancel',{})[0],200)
            status=self.request('POST',f'/api/v1/worker/tasks/{tid}/update',{'lease':job['lease'],'state':'running'},authorization='Bearer worker')[1]['state']
            self.assertEqual(status,'cancelling')
            self.request('POST',f'/api/v1/worker/tasks/{tid}/update',{'lease':job['lease'],'state':'completed','result':{'output':'late'}},authorization='Bearer worker')
            self.assertEqual(self.request('GET',f'{base}/{tid}')[1]['state'],'cancelled')
            self.assertEqual(self.request('DELETE',f'{base}/{tid}')[0],200)
            self.assertEqual(self.request('GET',f'{base}/{tid}')[0],404)
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                self.assertIsNone(db.execute('SELECT id FROM worker_tasks WHERE id=?',(tid,)).fetchone())
                self.assertIsNotNone(db.execute('SELECT task_id FROM task_cleanup_queue WHERE task_id=?',(tid,)).fetchone())
            _,queued=self.request('POST',base,{'kind':'playground','model_id':mid,'input':'another'})
            self.assertGreater(queued['id'],tid)
            self.assertEqual(self.request('POST',f'{base}/{queued["id"]}/cancel',{})[0],200)
            self.assertEqual(self.request('GET',f'{base}/{queued["id"]}')[1]['state'],'cancelled')
            self.assertIsNone(self.request('POST','/api/v1/worker/tasks/claim',{},authorization='Bearer worker')[1]['task'])

    def test_model_search_is_read_only_and_reports_upstream_failure(self):
        from urllib.error import URLError
        with patch('llmtron.app.search_models', return_value=[{'id':'Org/Model','revision':'a'*40}]):
            status,body=self.request('GET','/api/v1/model-search?q=Model')
            self.assertEqual(status,200);self.assertEqual(body['models'][0]['id'],'Org/Model')
        with patch('llmtron.app.search_models', side_effect=URLError('offline')):
            status,body=self.request('GET','/api/v1/model-search?q=Model')
            self.assertEqual(status,503);self.assertIn('manually',body['error'])

    def test_dataset_export_endpoint_returns_zip_for_own_project_only(self):
        import zipfile
        _,project=self.request('POST','/api/v1/projects',{'name':'Export','task_type':'text'});pid=project['id']
        with database(Path(self.tmp.name)/'data.sqlite3') as db:
            vid=db.execute("INSERT INTO versions(project_id,name,seed,sha256) VALUES (?,'v','42','hash')",(pid,)).lastrowid
            db.execute('INSERT INTO version_examples VALUES (?,?,?,?)',(vid,1,'train',canonical({'id':1,'input':'prompt','output':'answer','label_origin':'human','review_state':'reviewed','group_key':''})))
        socket=FakeSocket(f'GET /api/v1/projects/{pid}/versions/{vid}/export HTTP/1.0\r\n\r\n'.encode())
        self.handler(socket,('127.0.0.1',1),None)
        headers,body=socket.output.getvalue().split(b'\r\n\r\n',1)
        self.assertIn(b'200 OK',headers);self.assertIn(b'application/zip',headers)
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            self.assertEqual(json.loads(archive.read('train.jsonl'))['output'],'answer')
        _,other=self.request('POST','/api/v1/projects',{'name':'Other','task_type':'text'})
        self.assertEqual(self.request('GET',f'/api/v1/projects/{other["id"]}/versions/{vid}/export')[0],404)

    def test_model_catalog_is_global_and_removal_is_recoverable(self):
        with patch.dict(os.environ, {'LLM_TRON_TRAINING_ENABLED':'1'}):
            model=self.request('GET','/api/v1/models')[1]['models'][0]
            self.assertEqual(self.request('DELETE',f'/api/v1/models/{model["id"]}')[0],200)
            self.assertEqual(self.request('GET','/api/v1/models')[1]['models'],[])
            status,_=self.request('POST','/api/v1/models',{'model':model['model'],'revision':model['revision']})
            self.assertEqual(status,200)
            self.assertEqual(len(self.request('GET','/api/v1/models')[1]['models']),1)

    def test_preserved_text_project_uses_plain_text_and_keeps_splits(self):
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker', 'LLM_TRON_TRAINING_ENABLED':'1'}):
            _,project=self.request('POST','/api/v1/projects',{'name':'Derived','task_type':'text'});pid=project['id']
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                db.execute("INSERT INTO project_context(project_id,details,system_prompt,output_schema,split_policy) VALUES (?,'{}','Text only','{}','preserve_text')",(pid,))
                for n,split in enumerate(('train','valid'),1):
                    inp=canonical({'name':str(n),'ingredients':[{'name':str(n)}]})
                    eid=db.execute("INSERT INTO examples(project_id,input,output,label_origin,review_state,group_key) VALUES (?,?,'plain response','imported','unreviewed',?)",(pid,inp,str(n))).lastrowid
                    db.execute('INSERT INTO example_sources VALUES (?,?,?,?)',(eid,str(n),split,canonical({'group_id':str(n),'derived_label_origin':'imported'})))
            status,version=self.request('POST',f'/api/v1/projects/{pid}/versions',{'name':'v'})
            self.assertEqual(status,201)
            vid=version['id']; _,run=self.request('POST',f'/api/v1/projects/{pid}/runs',{'name':'run','base_model':'HuggingFaceTB/SmolLM2-135M-Instruct','version_id':vid,'config':{}})
            cfg=json.loads(run['config']);self.assertEqual(cfg['system_prompt'],'Text only')
            self.request('POST','/api/v1/worker/heartbeat',{'name':'gpu','details':{'capabilities':['dynamic_model_v1'],'model_revision':'12fd25f77366fa6b3b4b768ec3050bf629380bac','max_seq_length':3072}},authorization='Bearer worker')
            self.assertEqual(self.request('POST',f'/api/v1/projects/{pid}/runs/{run["id"]}/queue',{})[0],200)
            job=self.request('POST','/api/v1/worker/jobs/claim',{'capabilities':['dynamic_model_v1']},authorization='Bearer worker')[1]['job']
            self.assertEqual({x['split'] for x in job['dataset']},{'train','valid'});self.assertEqual(job['dataset'][0]['example']['output'],'plain response')

    def test_invalid_project_does_not_create_record(self):
        status, _ = self.request('POST', '/api/v1/projects', {'name': ' ', 'task_type': 'text'})
        self.assertEqual(status, 400)
        status, _ = self.request('POST', '/api/v1/projects', {'name': 'Test', 'task_type': 'unknown'})
        self.assertEqual(status, 400)
        self.assertEqual(self.request('GET', '/api/v1/projects')[1]['projects'], [])


    def test_import_is_atomic_and_versions_are_immutable_and_isolated(self):
        _, project = self.request('POST', '/api/v1/projects', {'name': 'Dataset', 'task_type': 'text'})
        base = f"/api/v1/projects/{project['id']}"
        valid = [
            {'input': 'same', 'output': 'one', 'group_key': 'a'},
            {'input': 'same', 'output': 'two'},
            {'input': 'related', 'output': 'three', 'group_key': 'a'},
            {'input': 'other', 'output': 'four'},
            {'input': 'third', 'output': 'five'},
        ]
        content = '\n'.join(json.dumps(x) for x in valid)
        status, _ = self.request('POST', base + '/imports', {'content': content + '\nnot json'})
        self.assertEqual(status, 400)
        self.assertEqual(self.request('GET', base + '/examples')[1]['examples'], [])
        self.assertEqual(self.request('POST', base + '/imports', {'content': content})[0], 201)
        _, version = self.request('POST', base + '/versions', {'name': 'v1', 'seed': '42'})
        _, detail = self.request('GET', base + '/versions/' + str(version['id']))
        splits = {x['example']['input']: x['split'] for x in detail['examples']}
        self.assertEqual(splits['same'], splits['related'])
        self.assertEqual(set(splits.values()), {'train', 'valid', 'test'})
        first = dict(detail['examples'][0]['example'])
        first['output'] = 'edited'
        self.assertEqual(self.request('PUT', base + '/examples/' + str(first['id']), first)[0], 200)
        _, after = self.request('GET', base + '/versions/' + str(version['id']))
        self.assertEqual(after, detail)

    def test_import_chat_examples_keeps_split_and_source_and_allows_edits(self):
        _, project = self.request('POST', '/api/v1/projects', {'name':'Chat import', 'task_type':'text'})
        base = f"/api/v1/projects/{project['id']}"
        rows = [
            {'messages':[{'role':'user','content':'prompt one'},{'role':'assistant','content':'answer one'}], 'split':'train', 'provenance':{'id':'recipe-1','license':'example'}},
            {'messages':[{'role':'user','content':'prompt two'},{'role':'assistant','content':'answer two'}], 'split':'valid', 'provenance':{'id':'recipe-2'}},
        ]
        status, result = self.request('POST', base+'/imports', {'content':'\n'.join(json.dumps(row) for row in rows)})
        self.assertEqual((status,result['count']), (201,2))
        examples = self.request('GET', base+'/examples')[1]['examples']
        self.assertEqual(examples[0]['input'], 'prompt one')
        self.assertEqual(examples[0]['output'], 'answer one')
        self.assertEqual(examples[0]['source']['provenance']['license'], 'example')
        self.assertEqual(examples[0]['source']['split'], 'train')
        example = examples[0].copy(); example['output'] = 'updated'
        self.assertEqual(self.request('PUT',base+'/examples/'+str(example['id']),example)[0],200)
        bad = {'messages':[{'role':'system','content':'instructions'}, *rows[0]['messages']]}
        status, result = self.request('POST',base+'/imports', {'content':json.dumps(bad)})
        self.assertEqual(status,400)
        self.assertIn('exactly one user turn',result['error'])
        self.assertEqual(len(self.request('GET',base+'/examples')[1]['examples']),2)

    def test_project_route_serves_spa_on_refresh(self):
        static = Path(self.tmp.name) / 'static'
        static.mkdir()
        (static / 'index.html').write_text('<html>workspace</html>')
        request = b'GET /projects/12/runs HTTP/1.0\r\n\r\n'
        socket = FakeSocket(request)
        with patch('llmtron.app.STATIC', static):
            self.handler(socket, ('127.0.0.1', 1), None)
        headers, body = socket.output.getvalue().split(b'\r\n\r\n', 1)
        self.assertIn(b'200 OK', headers)
        self.assertEqual(body, b'<html>workspace</html>')

    def test_training_actions_are_open_but_worker_authentication_is_required(self):
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN': 'worker-secret', 'LLM_TRON_TRAINING_ENABLED': '1'}):
            _, project = self.request('POST', '/api/v1/projects', {'name': 'Runs', 'task_type': 'text'})
            base = f"/api/v1/projects/{project['id']}"
            for number in range(4):
                self.request('POST', base + '/examples', {'input': str(number), 'output': 'answer'})
            _, version = self.request('POST', base + '/versions', {'name': 'v1', 'seed': '42'})
            _, run = self.request('POST', base + '/runs', {'name': 'draft', 'base_model': 'HuggingFaceTB/SmolLM2-135M-Instruct', 'version_id': version['id']})
            queue = base + '/runs/' + str(run['id']) + '/queue'
            self.assertEqual(self.request('POST', queue, {})[0], 200)
            claim = '/api/v1/worker/jobs/claim'
            self.assertEqual(self.request('POST', claim, {})[0], 401)
            status, result = self.request('POST', claim, {}, authorization='Bearer worker-secret')
            self.assertEqual(status, 200)
            self.assertTrue(result['job'])
            self.assertNotIn('test', {row['split'] for row in result['job']['dataset']})
            job = result['job']
            worker_path = '/api/v1/worker/jobs/' + str(job['attempt_id'])
            auth = 'Bearer worker-secret'
            self.assertEqual(self.request('POST', worker_path + '/update', {'lease': job['lease'], 'state': 'running'}, authorization=auth)[0], 200)
            artifact = {'lease': job['lease'], 'name': 'adapter/adapter_config.json', 'content': base64.b64encode(b'{"test":true}').decode()}
            self.assertEqual(self.request('POST', worker_path + '/artifact', artifact, authorization=auth)[0], 200)
            self.assertEqual(self.request('POST', worker_path + '/artifact', artifact, authorization=auth)[0], 200)
            artifact['name'] = '../outside'
            self.assertEqual(self.request('POST', worker_path + '/artifact', artifact, authorization=auth)[0], 400)
            larger_artifact = {'lease': job['lease'], 'name': 'checkpoint-1/adapter_model.safetensors', 'content': base64.b64encode(b'x' * 6304096).decode()}
            self.assertEqual(self.request('POST', worker_path + '/artifact', larger_artifact, authorization=auth)[0], 200)
            status, detail = self.request('GET', base + '/runs/' + str(run['id']))
            self.assertEqual(status, 200)
            self.assertEqual(detail['artifacts'][0]['name'], 'adapter/adapter_config.json')
            evaluation={'base':{'examples':1},'adapter':{'examples':1},'examples':[]}
            upload={'lease':job['lease'],'name':'evaluation.json','content':base64.b64encode(json.dumps(evaluation).encode()).decode()}
            self.assertEqual(self.request('POST',worker_path+'/artifact',upload,authorization=auth)[0],200)
            eval_path=base+'/runs/'+str(run['id'])+'/evaluation'
            self.assertEqual(self.request('GET',eval_path)[1],evaluation)
            cancel = base + '/runs/' + str(run['id']) + '/cancel'
            self.assertEqual(self.request('POST', cancel, {})[0], 200)
            self.assertEqual(self.request('POST', worker_path + '/status', {'lease': job['lease']}, authorization=auth)[1]['state'], 'cancelling')
            self.assertEqual(self.request('POST', worker_path + '/update', {'lease': job['lease'], 'state': 'cancelled'}, authorization=auth)[0], 200)
            run_path=base+'/runs/'+str(run['id'])
            self.assertEqual(self.request('DELETE',run_path)[0],200)
            self.assertEqual(self.request('GET',run_path)[0],404)
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                self.assertIsNone(db.execute('SELECT id FROM runs WHERE id=?',(run['id'],)).fetchone())
                self.assertEqual(db.execute('SELECT count(*) FROM job_artifacts WHERE attempt_id=?',(job['attempt_id'],)).fetchone()[0],0)
                self.assertEqual(db.execute('SELECT count(*) FROM job_events WHERE attempt_id=?',(job['attempt_id'],)).fetchone()[0],0)
            self.assertFalse((Path(self.tmp.name)/'artifacts'/str(job['attempt_id'])).exists())
            heartbeat=self.request('POST','/api/v1/worker/heartbeat',{'name':'worker','details':{}},authorization=auth)[1]
            self.assertIn(job['attempt_id'],heartbeat['cleanup_attempts'])
            self.assertEqual(self.request('POST','/api/v1/worker/cleanup',{'attempts':[job['attempt_id']]},authorization=auth)[0],200)
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                self.assertEqual(db.execute('SELECT count(*) FROM run_cleanup_queue').fetchone()[0],0)

    def test_study_prune_endpoint_keeps_results_and_queues_worker_cleanup(self):
        from llmtron import optimization
        with patch.dict(os.environ, {'LLM_TRON_TRAINING_ENABLED':'1','LLM_TRON_WORKER_TOKEN':'worker'}):
            _,project=self.request('POST','/api/v1/projects',{'name':'Prune adapters','task_type':'text'})
            pid=project['id']; root=Path(self.tmp.name)
            with database(root/'data.sqlite3') as db:
                jobs.install(db); tasks.install(db); optimization.install(db)
                vid=db.execute("INSERT INTO versions(project_id,name,seed,sha256) VALUES (?,'v','1','hash')",(pid,)).lastrowid
                db.execute("INSERT INTO version_examples(version_id,example_id,split,snapshot) VALUES (?,1,'valid','{}')",(vid,))
                source=db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,?,'source','model',?,'draft')",(pid,vid,json.dumps({'settings_version':2,'model_revision':'a'*40}))).lastrowid
                sid=optimization.create(db,pid,source,'study',{'trial_limit':3,'space':{'learning_rate':[.00001,.001]}})
                for number,loss in ((1,.5),(2,.8)):
                    rid=db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,?,?,'model','{}','completed')",(pid,vid,f'trial {number}')).lastrowid
                    db.execute("INSERT INTO optimization_trials(study_id,number,run_id,params) VALUES (?,?,?,'{}')",(sid,number,rid))
                    aid=db.execute("INSERT INTO job_attempts(run_id,lease_hash,state) VALUES (?,'h','completed')",(rid,)).lastrowid
                    db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(aid,json.dumps({'event':'checkpoint','step':10,'validation_loss':loss})))
                    for name in ('adapter/adapter_config.json','adapter/adapter_model.safetensors','manifest.json'):
                        db.execute('INSERT INTO job_artifacts(attempt_id,name,sha256,size) VALUES (?,?,?,1)',(aid,name,'hash'))
                        file=root/'artifacts'/str(aid)/name;file.parent.mkdir(parents=True,exist_ok=True);file.write_text('x')
                    if number==2: removed_attempt=aid
            response=self.request('POST',f'/api/v1/projects/{pid}/optimizations/{sid}/prune-adapters',{})
            self.assertEqual(response[0],200); self.assertEqual(response[1]['removed_trials'],1)
            group=self.request('GET',f'/api/v1/projects/{pid}/optimizations/{sid}')[1]
            self.assertTrue(group['trials'][0]['adapter_available']);self.assertFalse(group['trials'][1]['adapter_available'])
            self.assertEqual(group['trials'][1]['validation_loss'],.8)
            heartbeat=self.request('POST','/api/v1/worker/heartbeat',{'name':'worker'},authorization='Bearer worker')[1]
            self.assertIn(removed_attempt,heartbeat['cleanup_attempts'])
            self.assertTrue((root/'artifacts'/str(removed_attempt)/'manifest.json').exists())
            self.assertFalse((root/'artifacts'/str(removed_attempt)/'adapter').exists())

    def test_evaluation_displays_adapter_and_preserves_base_model_identity(self):
        with patch.dict(os.environ, {'LLM_TRON_TRAINING_ENABLED':'1'}):
            _,project=self.request('POST','/api/v1/projects',{'name':'Evaluation provenance','task_type':'text'})
            pid=project['id']; base=f'/api/v1/projects/{pid}/tasks'
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                jobs.install(db); tasks.install(db)
                vid=db.execute("INSERT INTO versions(project_id,name,seed,sha256) VALUES (?,'v','1','hash')",(pid,)).lastrowid
                rid=db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,?,'Great adapter','example/model','{}','completed')",(pid,vid)).lastrowid
                aid=db.execute("INSERT INTO job_attempts(run_id,lease_hash,state) VALUES (?,'h','completed')",(rid,)).lastrowid
                for name in ('adapter/adapter_config.json','adapter/adapter_model.safetensors'):
                    db.execute('INSERT INTO job_artifacts(attempt_id,name,sha256,size) VALUES (?,?,?,1)',(aid,name,'hash'))
                adapted=db.execute("INSERT INTO worker_tasks(project_id,kind,payload,state,result) VALUES (?,'evaluation',?,'completed','{}')",(pid,json.dumps({'model':'example/model','adapter_attempt_id':aid}))).lastrowid
                plain=db.execute("INSERT INTO worker_tasks(project_id,kind,payload,state,result) VALUES (?,'evaluation',?,'completed','{}')",(pid,json.dumps({'model':'example/model'}))).lastrowid
            listed={x['id']:x for x in self.request('GET',base)[1]['tasks']}
            self.assertEqual(listed[adapted]['adapter_name'],'Great adapter')
            self.assertEqual(listed[adapted]['adapter_run_id'],rid)
            self.assertTrue(listed[adapted]['adapter_available'])
            self.assertNotIn('payload',listed[adapted])
            self.assertIsNone(listed[plain]['adapter_attempt_id'])
            detail=self.request('GET',f'{base}/{adapted}')[1]
            self.assertEqual(detail['adapter_name'],'Great adapter')
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                db.execute("DELETE FROM job_artifacts WHERE attempt_id=? AND name='adapter/adapter_model.safetensors'",(aid,))
            self.assertEqual(self.request('POST',f'{base}/{adapted}/rerun',{})[0],400)
            self.assertFalse(self.request('GET',f'{base}/{adapted}')[1]['adapter_available'])

    def test_worker_heartbeat_requires_token_and_reports_status(self):
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN': 'secret'}):
            path = '/api/v1/worker/heartbeat'
            payload = {'name': 'gpu-worker', 'details': {'gpus': []}}
            self.assertEqual(self.request('POST', path, payload)[0], 401)
            self.assertEqual(self.request('POST', path, payload, 'Bearer wrong')[0], 401)
            self.assertEqual(self.request('POST', path, payload, 'Bearer secret')[0], 200)
            capabilities = self.request('GET', '/api/v1/capabilities')[1]
            self.assertEqual(capabilities['worker']['state'], 'online')
            self.assertFalse(capabilities['training'])

    def test_saved_prompt_and_reserved_data_are_isolated(self):
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':'worker', 'LLM_TRON_TRAINING_ENABLED':'1'}):
            _, project=self.request('POST','/api/v1/projects',{'name':'Classification','task_type':'text'})
            pid=project['id']; schema={'type':'object','required':['category'],'properties':{'category':{'enum':['A','B']}}}
            with database(Path(self.tmp.name)/'data.sqlite3') as db:
                db.execute("INSERT INTO project_context(project_id,details,system_prompt,output_schema,training_block_reason,split_policy) VALUES (?,'{}','full system',?,'','preserve')",(pid,canonical(schema)))
                vid=db.execute("INSERT INTO versions(project_id,name,seed,sha256) VALUES (?,'v','seed','hash')",(pid,)).lastrowid
                for i,split in enumerate(('train','valid'),1):
                    item={'id':i,'input':f'input {i}','output':canonical({'category':'A'})}
                    db.execute('INSERT INTO version_examples(version_id,example_id,split,snapshot) VALUES (?,?,?,?)',(vid,i,split,canonical(item)))
                db.execute("INSERT INTO heldout_examples(project_id,source_id,input,source_record) VALUES (?,'heldout','reserved','{}')",(pid,))
            base=f'/api/v1/projects/{pid}'
            _, run=self.request('POST',base+'/runs',{'name':'run','base_model':'HuggingFaceTB/SmolLM2-135M-Instruct','version_id':vid,'config':{'max_seq_length':2048}})
            config=json.loads(run['config']); self.assertEqual(config['system_prompt'],'full system'); self.assertEqual(config['max_seq_length'],2048)
            self.assertEqual(self.request('POST',base+'/runs/'+str(run['id'])+'/queue',{})[0],200)
            job=self.request('POST','/api/v1/worker/jobs/claim',{'capabilities':['dynamic_model_v1']},authorization='Bearer worker')[1]['job']
            self.assertEqual(job['system_prompt'],'full system'); self.assertEqual(job['max_seq_length'],2048)
            self.assertNotIn('test',{item['split'] for item in job['dataset']})

    def test_heldout_review_requires_attestation_and_cannot_overwrite(self):
        _, project = self.request('POST', '/api/v1/projects', {'name': 'Review', 'task_type': 'text'})
        pid = project['id']
        schema={'type':'object','required':['category'],'properties':{'category':{'enum':['A','B']}}}
        record={'text':'example'}
        with database(Path(self.tmp.name) / 'data.sqlite3') as db:
            db.execute("INSERT INTO project_context(project_id,details,system_prompt,output_schema) VALUES (?,'{}','prompt',?)", (pid,canonical(schema)))
            hid=db.execute("INSERT INTO heldout_examples(project_id,source_id,input,source_record) VALUES (?,'test',?,'{}')", (pid,canonical(record))).lastrowid
        path=f'/api/v1/projects/{pid}/heldout/{hid}'
        label={'category':'A'}
        self.assertEqual(self.request('PUT',path,{'reviewer':'reviewer','output':label})[0],400)
        self.assertEqual(self.request('PUT',path,{'reviewer':'reviewer','output':label,'independent':True})[0],200)
        self.assertEqual(self.request('PUT',path,{'reviewer':'other','output':label,'independent':True})[0],400)
        record=self.request('GET',f'/api/v1/projects/{pid}/heldout')[1]['examples'][0]
        self.assertEqual(record['reviewer'],'reviewer')

    def test_static_asset_path_rejects_traversal(self):
        status, body = self.request('GET', '/assets/../llmtron/app.py')
        self.assertEqual(status, 404)
        self.assertEqual(body['error'], 'Not found')

    def test_run_draft_requires_project_version(self):
        _, project = self.request('POST', '/api/v1/projects', {'name': 'Runs', 'task_type': 'text'})
        base = f"/api/v1/projects/{project['id']}"
        status, _ = self.request('POST', base + '/runs', {'name': 'draft', 'base_model': 'model', 'version_id': 999})
        self.assertEqual(status, 400)
        self.assertFalse(self.request('GET', '/api/v1/capabilities')[1]['training'])

if __name__ == '__main__':
    unittest.main()
