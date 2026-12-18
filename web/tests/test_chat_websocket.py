"""Exercise authenticated chat delivery through real local WebSockets."""
import json
import contextlib
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from werkzeug.serving import make_server
from simple_websocket import Client, ConnectionClosed
from llmtron.app import handler_for
from llmtron.gateway import create_gateway
from llmtron.store import database, digest
from llmtron import jobs, tasks, chat


class ChatWebSocketTest(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{'LLM_TRON_SECURE_COOKIES':'0','LLM_TRON_TRAINING_ENABLED':'1','LLM_TRON_WORKER_TOKEN':'test-worker'})
        self.env.start();self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name);self.path=root/'llm-tron.sqlite3'
        self.core=ThreadingHTTPServer(('127.0.0.1',0),handler_for(self.path));threading.Thread(target=self.core.serve_forever,daemon=True).start()
        self.app=create_gateway(root,self.core.server_address);self.client=self.app.test_client()
        csrf=self.client.get('/api/v1/auth/session').get_json()['csrf_token']
        self.assertEqual(self.client.post('/api/v1/auth/setup',json={'username':'admin','password':'a-strong-passphrase','registration_policy':'admin'},headers={'X-CSRFToken':csrf,'User-Agent':'llmtron-test'}).status_code,201)
        self.cookie=self.client.get_cookie('llmtron_session').value
        with database(self.path) as db:
            jobs.install(db);tasks.install(db)
            db.execute("INSERT INTO projects(id,name,description,task_type) VALUES (1,'p','','text')")
            db.execute("INSERT INTO chat_conversations(id,project_id) VALUES (1,1)")
            db.execute("INSERT INTO worker_tasks(id,project_id,kind,payload,state,lease_hash) VALUES (1,1,'playground','{}','running',?)",(digest('lease'),))
            db.execute("INSERT INTO chat_turns(conversation_id,task_id,request_key,input,model,revision) VALUES (1,1,'request-key','question','example/model','revision')")
        self.server=make_server('127.0.0.1',0,self.app,threaded=True);threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.origin=f'http://127.0.0.1:{self.server.server_port}'
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.core.shutdown();self.core.server_close();self.tmp.cleanup();self.env.stop()
    def connect(self,path,cookie=True):
        # simple-websocket's client sends a Host header without the port.
        headers={'Origin':'http://127.0.0.1','User-Agent':'llmtron-test'}
        if cookie: headers['Cookie']='llmtron_session='+self.cookie
        return Client.connect(self.origin.replace('http:','ws:')+path,headers=headers)
    def test_partial_text_arrives_on_socket_and_project_scope_is_enforced(self):
        ws=self.connect('/api/v1/projects/1/tasks/1/stream')
        try:
            first=json.loads(ws.receive(timeout=5));self.assertEqual((first['state'],first['seq']),('running',0))
            body={'lease':'lease','state':'running','progress':{'event':'chat_stream','seq':1,'text':'Hello '}}
            response=self.client.post('/api/v1/worker/tasks/1/update',json=body,headers={'Authorization':'Bearer test-worker'})
            self.assertEqual(response.status_code,200)
            fragment=json.loads(ws.receive(timeout=5));self.assertEqual((fragment['seq'],fragment['output']),(1,'Hello '))
            body['progress']={'event':'chat_stream','seq':2,'text':'world'}
            self.assertEqual(self.client.post('/api/v1/worker/tasks/1/update',json=body,headers={'Authorization':'Bearer test-worker'}).status_code,200)
            fragment=json.loads(ws.receive(timeout=5));self.assertEqual((fragment['seq'],fragment['output']),(2,'Hello world'))
            self.assertEqual(self.client.post('/api/v1/worker/tasks/1/update',json={'lease':'lease','state':'completed','result':{'output':'Hello world'}},headers={'Authorization':'Bearer test-worker'}).status_code,200)
            self.assertEqual(json.loads(ws.receive(timeout=5))['state'],'completed')
        finally:
            with contextlib.suppress(ConnectionClosed): ws.close()
        other=self.connect('/api/v1/projects/2/tasks/1/stream')
        try:
            with self.assertRaises(ConnectionClosed): other.receive(timeout=5)
        finally:
            with contextlib.suppress(ConnectionClosed): other.close()
        anon=self.connect('/api/v1/projects/1/tasks/1/stream',cookie=False)
        try:
            with self.assertRaises(ConnectionClosed): anon.receive(timeout=5)
        finally:
            with contextlib.suppress(ConnectionClosed): anon.close()

    def test_worker_socket_accepts_only_replay_safe_chat_fragments(self):
        browser=self.connect('/api/v1/projects/1/tasks/1/stream')
        worker=Client.connect(self.origin.replace('http:','ws:')+'/api/v1/worker/stream',headers={'Authorization':'Bearer test-worker'})
        try:
            self.assertEqual(json.loads(browser.receive(timeout=5))['seq'],0)
            fragment={'path':'/api/v1/worker/tasks/1/update','body':{'lease':'lease','state':'running','progress':{'event':'chat_stream','seq':1,'text':'Hello '}}}
            worker.send(json.dumps(fragment));self.assertEqual(json.loads(worker.receive(timeout=5))['status'],200)
            self.assertEqual(json.loads(browser.receive(timeout=5))['output'],'Hello ')
            worker.send(json.dumps(fragment));self.assertEqual(json.loads(worker.receive(timeout=5))['status'],200)
            with database(self.path) as db:
                row=db.execute('SELECT output,stream_seq FROM chat_turns WHERE task_id=1').fetchone()
                self.assertEqual((row['output'],row['stream_seq']),('Hello ',1))
            worker.send(json.dumps({'path':'/api/v1/worker/tasks/1/update','body':{'lease':'lease','state':'completed'}}))
            self.assertEqual(json.loads(worker.receive(timeout=5))['status'],400)
        finally:
            with contextlib.suppress(ConnectionClosed): worker.close()
            with contextlib.suppress(ConnectionClosed): browser.close()
