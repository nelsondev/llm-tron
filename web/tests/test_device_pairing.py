import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from llmtron.app import handler_for
from llmtron.gateway import create_gateway
from llmtron.store import database
from llmtron import worker_auth


class DevicePairingTest(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{'LLM_TRON_SECURE_COOKIES':'0','LLM_TRON_TRAINING_ENABLED':'1','LLM_TRON_WORKER_TOKEN':'legacy-secret'});self.env.start()
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.path=self.root/'llm-tron.sqlite3'
        self.core=ThreadingHTTPServer(('127.0.0.1',0),handler_for(self.path));threading.Thread(target=self.core.serve_forever,daemon=True).start()
        self.app=create_gateway(self.root,self.core.server_address);self.client=self.app.test_client()
    def tearDown(self): self.core.shutdown();self.core.server_close();self.tmp.cleanup();self.env.stop()
    def csrf(self): return self.client.get('/api/v1/auth/session').get_json()['csrf_token']
    def admin(self):
        r=self.client.post('/api/v1/auth/setup',json={'username':'admin','password':'pass','registration_policy':'single'},headers={'X-CSRFToken':self.csrf()});self.assertEqual(r.status_code,201)
    def create(self):
        token='worker-credential-'+'a'*40; secret='poll-secret-'+'b'*40
        r=self.client.post('/api/v1/worker/requests',json={'name':'GPU worker','credential_hash':worker_auth.token_hash(token),'poll_hash':worker_auth.token_hash(secret)})
        self.assertEqual(r.status_code,201);return r.get_json(),token,secret
    def test_worker_requires_approval_and_secret(self):
        request,token,secret=self.create()
        def status(key): return self.client.post('/api/v1/worker/requests/status',json={'request_id':request['request_id'],'poll_secret':key})
        self.assertEqual(status(secret).get_json()['state'],'pending')
        self.assertEqual(status('wrong-secret-'+'c'*40).status_code,404)
        self.assertEqual(self.client.post('/api/v1/worker/heartbeat',json={'name':'w'},headers={'Authorization':'Bearer '+token}).status_code,401)
        self.admin(); headers={'X-CSRFToken':self.csrf()}
        self.assertEqual(self.client.post('/api/v1/settings/worker-requests/lookup',json={'code':request['code']},headers=headers).get_json()['name'],'GPU worker')
        self.assertEqual(self.client.post('/api/v1/settings/worker-requests/approve',json={'code':request['code']},headers=headers).status_code,200)
        self.assertEqual(self.client.post('/api/v1/settings/worker-requests/approve',json={'code':request['code']},headers=headers).status_code,404)
        self.assertEqual(status(secret).get_json()['state'],'approved')
        self.assertEqual(self.client.post('/api/v1/worker/heartbeat',json={'name':'w'},headers={'Authorization':'Bearer '+token}).status_code,200)
        with database(self.path) as db:
            row=db.execute('SELECT * FROM worker_pairing_requests').fetchone(); self.assertNotIn(token,str(dict(row)));self.assertNotIn(secret,str(dict(row)))
    def test_approval_requires_admin_and_no_online_worker(self):
        req,_,_=self.create();self.assertEqual(self.client.post('/api/v1/settings/worker-requests/lookup',json={'code':req['code']},headers={'X-CSRFToken':self.csrf()}).status_code,403)
        self.admin();headers={'X-CSRFToken':self.csrf()}
        self.assertEqual(self.client.post('/api/v1/worker/heartbeat',json={'name':'old'},headers={'Authorization':'Bearer legacy-secret'}).status_code,200)
        self.assertEqual(self.client.post('/api/v1/settings/worker-requests/approve',json={'code':req['code']},headers=headers).status_code,409)
        with database(self.path) as db:db.execute("UPDATE worker_status SET last_seen=datetime('now','-5 minutes')")
        self.assertEqual(self.client.post('/api/v1/settings/worker-requests/approve',json={'code':req['code']},headers=headers).status_code,200)
    def test_approval_does_not_interrupt_recovering_work(self):
        req,_,_=self.create();self.admin();headers={'X-CSRFToken':self.csrf()}
        with database(self.path) as db:
            db.execute("INSERT INTO projects(name,description,task_type) VALUES ('p','','text')")
            db.execute("INSERT INTO versions(project_id,name,seed,sha256) VALUES (1,'v','1','x')")
            db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (1,1,'r','m','{}','running')")
        self.assertEqual(self.client.post('/api/v1/settings/worker-requests/approve',json={'code':req['code']},headers=headers).status_code,409)
        with database(self.path) as db:db.execute("UPDATE runs SET status='interrupted' WHERE id=1")
        self.assertEqual(self.client.post('/api/v1/settings/worker-requests/approve',json={'code':req['code']},headers=headers).status_code,200)

    def test_expiry(self):
        with database(self.path) as db: req=worker_auth.create_device_request(db,'gpu',worker_auth.token_hash('token'),worker_auth.token_hash('secret'),now=100)
        with database(self.path) as db:self.assertIsNone(worker_auth.device_request_by_code(db,req['code'],now=700))


class DeviceBootstrapTest(unittest.TestCase):
    def test_restart_resumes_pending_request(self):
        spec=importlib.util.spec_from_file_location('pairing_restart',Path(__file__).resolve().parents[2]/'worker/nvidia/pairing.py');pairing=importlib.util.module_from_spec(spec);spec.loader.exec_module(pairing)
        class Response:
            def __init__(self, value): self.value=value
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def read(self,*args): return json.dumps(self.value).encode()
        class Opener:
            created=0
            approved=False
            def open(self,req,timeout):
                if req.full_url.endswith('/requests'):
                    self.created+=1;return Response({'request_id':'r'*32,'code':'ABCDEFGH'})
                return Response({'state':'approved' if self.approved else 'pending'})
        opener=Opener()
        with tempfile.TemporaryDirectory() as d, patch.object(pairing.urllib.request,'build_opener',return_value=opener):
            def stop(_): raise RuntimeError('simulated interruption')
            with self.assertRaises(RuntimeError):pairing.ensure_credential('https://example.test',d,None,'worker',sleep=stop)
            pending=Path(d)/'pairing-pending.json';self.assertEqual(pending.stat().st_mode & 0o777,0o600);secret=json.loads(pending.read_text())['token']
            opener.approved=True
            self.assertEqual(pairing.ensure_credential('https://example.test',d,None,'worker',sleep=lambda _:None),secret)
            self.assertEqual(opener.created,1)

    def test_bootstrap_persists_private_token_after_approval(self):
        spec=importlib.util.spec_from_file_location('pairing',Path(__file__).resolve().parents[2]/'worker/nvidia/pairing.py');pairing=importlib.util.module_from_spec(spec);spec.loader.exec_module(pairing)
        class Response:
            def __init__(self, value): self.value=value
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def read(self,*args): return json.dumps(self.value).encode()
        class Opener:
            def open(self,req,timeout):
                if req.full_url.endswith('/requests'):
                    self.registration=json.loads(req.data);return Response({'request_id':'r'*32,'code':'ABCDEFGH'})
                return Response({'state':'approved'})
        opener=Opener()
        with tempfile.TemporaryDirectory() as d, patch.object(pairing.urllib.request,'build_opener',return_value=opener):
            token=pairing.ensure_credential('https://example.test',d,None,'worker',sleep=lambda _:None)
            path=Path(d)/'worker-token';self.assertEqual(path.read_text().strip(),token);self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertFalse((Path(d)/'pairing-pending.json').exists());self.assertEqual(opener.registration['credential_hash'],hashlib.sha256(token.encode()).hexdigest())
