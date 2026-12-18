import os
import io
import json
import hashlib
import zipfile
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

try:
    from llmtron.gateway import create_gateway
except ModuleNotFoundError:
    create_gateway = None
from llmtron.app import handler_for

@unittest.skipIf(create_gateway is None, 'Install web/requirements.txt for gateway tests')
class GatewayTest(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ, {'LLM_TRON_SECURE_COOKIES':'0','LLM_TRON_TRAINING_ENABLED':'1','LLM_TRON_WORKER_TOKEN':'worker-secret'})
        self.env.start();self.tmp=tempfile.TemporaryDirectory()
        self.core=ThreadingHTTPServer(('127.0.0.1',0),handler_for(Path(self.tmp.name)/'data.sqlite3'))
        self.thread=threading.Thread(target=self.core.serve_forever,daemon=True);self.thread.start()
        self.app=create_gateway(self.tmp.name,self.core.server_address);self.client=self.app.test_client()
    def tearDown(self):
        self.core.shutdown();self.core.server_close();self.tmp.cleanup();self.env.stop()
    def csrf(self): return self.client.get('/api/v1/auth/session').get_json()['csrf_token']
    def test_only_hashed_static_assets_are_cached_privately(self):
        with self.app.test_request_context('/assets/index-ABCDEFGH.js'):
            response=self.app.process_response(self.app.make_response('asset'))
            self.assertEqual(response.headers['Cache-Control'],'private, max-age=31536000, immutable')
        with self.app.test_request_context('/api/v1/projects'):
            response=self.app.process_response(self.app.make_response('{}'))
            self.assertEqual(response.headers['Cache-Control'],'no-store')
        with self.app.test_request_context('/'):
            response=self.app.process_response(self.app.make_response('index'))
            self.assertNotIn('immutable',response.headers.get('Cache-Control',''))

    def test_export_downloads_require_auth_and_keep_provenance(self):
        from llmtron.store import database,canonical
        from llmtron import jobs,tasks
        data={'username':'admin','password':'a-strong-passphrase','registration_policy':'admin'}
        with database(Path(self.tmp.name)/'llm-tron.sqlite3') as conn:
            jobs.install(conn);tasks.install(conn)
            conn.execute("INSERT INTO projects(id,name,description,task_type) VALUES (1,'p','','text')")
            conn.execute("INSERT INTO versions(id,project_id,name,seed,sha256) VALUES (1,1,'v','1','hash')")
            conn.execute("INSERT INTO runs(id,project_id,version_id,name,base_model,config,status) VALUES (1,1,1,'r','example/model',?,'completed')",(canonical({'model_revision':'a'*40}),))
            conn.execute("INSERT INTO job_attempts(id,run_id,lease_hash,state) VALUES (1,1,'hash','completed')")
            for name in ('adapter_config.json','adapter_model.safetensors'):
                body=name.encode();path=Path(self.tmp.name)/'artifacts'/'1'/'adapter'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(body)
                conn.execute('INSERT INTO job_artifacts(attempt_id,name,sha256,size) VALUES (1,?,?,?)',('adapter/'+name,hashlib.sha256(body).hexdigest(),len(body)))
            conn.execute("INSERT INTO worker_tasks(id,project_id,kind,payload,state) VALUES (1,1,'model_export','{}','completed')")
            body=b'merged-archive';sha=hashlib.sha256(body).hexdigest();conn.execute('INSERT INTO model_exports(task_id,size,sha256,complete) VALUES (1,?,?,1)',(len(body),sha))
            path=Path(self.tmp.name)/'exports'/'1.zip';path.parent.mkdir();path.write_bytes(body)
        export='/api/v1/projects/1/exports/1/download';adapter='/api/v1/projects/1/runs/1/adapter.zip'
        self.assertEqual(self.client.get(export).status_code,401);self.assertEqual(self.client.get(adapter).status_code,401)
        self.assertEqual(self.client.post('/api/v1/auth/setup',json=data,headers={'X-CSRFToken':self.csrf()}).status_code,201)
        response=self.client.get(export,headers={'Range':'bytes=1-4'});self.assertEqual(response.status_code,206);self.assertEqual(response.data,body[1:5]);self.assertEqual(response.headers['Cache-Control'],'no-store')
        self.assertEqual(self.client.get('/api/v1/projects/2/exports/1/download').status_code,404)
        response=self.client.get(adapter);self.assertEqual(response.status_code,200)
        with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
            self.assertEqual(archive.read('adapter_config.json'),b'adapter_config.json');manifest=json.loads(archive.read('llm-tron-manifest.json'));self.assertEqual(manifest['base_revision'],'a'*40)
        (Path(self.tmp.name)/'artifacts'/'1'/'adapter'/'adapter_model.safetensors').write_bytes(b'corrupt')
        self.assertEqual(self.client.get(adapter).status_code,400)

    def test_setup_csrf_and_worker_are_separate(self):
        self.assertEqual(self.client.get('/healthz').status_code,200)
        self.assertEqual(self.client.get('/api/v1/projects').status_code,401)
        self.assertEqual(self.client.post('/api/v1/auth/setup',json={}).status_code,400)
        token=self.csrf();headers={'X-CSRFToken':token}
        data={'username':'admin','password':'a-strong-passphrase','registration_policy':'admin'}
        self.assertEqual(self.client.post('/api/v1/auth/setup',json=data,headers=headers).status_code,201)
        self.assertEqual(self.client.get('/api/v1/projects').status_code,200)
        self.assertEqual(self.client.post('/api/v1/projects',json={'name':'x'}).status_code,400)
        self.assertEqual(self.client.post('/api/v1/worker/heartbeat',json={'name':'w','details':{}},headers={'Authorization':'Bearer worker-secret'}).status_code,200)
        self.assertEqual(self.client.post('/api/v1/worker/heartbeat',json={'name':'w','details':{}},headers={'Authorization':'Bearer wrong'}).status_code,401)
        stolen=self.client.get_cookie('llmtron_session').value
        fresh=self.csrf();self.assertEqual(self.client.post('/api/v1/auth/logout',json={},headers={'X-CSRFToken':fresh}).status_code,200)
        self.assertEqual(self.client.get('/api/v1/projects').status_code,401)
        replay=self.app.test_client();replay.set_cookie('llmtron_session',stolen)
        self.assertEqual(replay.get('/api/v1/projects').status_code,401)
        fresh=self.csrf();self.assertEqual(self.client.post('/api/v1/auth/login',json={'username':'admin','password':'a-strong-passphrase'},headers={'X-CSRFToken':fresh}).status_code,200)
        self.assertEqual(self.client.post('/api/v1/auth/setup',json=data,headers={'X-CSRFToken':self.csrf()}).status_code,409)
    def test_validator_credentials_are_encrypted_private_and_endpoint_scoped(self):
        path='/api/v1/auth/validator-credentials'
        scope={'slot':'provider:openai','endpoint':'https://api.openai.com'}
        self.assertEqual(self.client.post(path,json=scope).status_code,400)  # CSRF applies before authentication
        data={'username':'admin','password':'a-strong-passphrase','registration_policy':'admin'}
        self.assertEqual(self.client.post('/api/v1/auth/setup',json=data,headers={'X-CSRFToken':self.csrf()}).status_code,201)
        headers={'X-CSRFToken':self.csrf()};secret='example-secret-never-real'
        self.assertEqual(self.client.put(path,json={**scope,'token':secret},headers=headers).status_code,200)
        self.assertNotIn(secret.encode(),(Path(self.tmp.name)/'auth.sqlite3').read_bytes())
        self.assertEqual(self.client.get(path).get_json()['credentials'],[scope])
        self.assertNotIn(secret,self.client.get(path).get_data(as_text=True))
        self.assertEqual(self.client.post(path,json=scope,headers=headers).get_json()['token'],secret)
        self.assertEqual(self.client.post(path,json={**scope,'endpoint':'https://evil.example'},headers=headers).status_code,400)
        custom={'slot':'project:1:node:judge','endpoint':'http://localhost:8000/v1'}
        self.assertEqual(self.client.put(path,json={**custom,'token':'local-key'},headers=headers).status_code,200)
        self.assertFalse(self.client.post(path,json={**custom,'endpoint':'http://localhost:8001/v1'},headers=headers).get_json()['configured'])
        self.assertEqual(self.client.post('/api/v1/auth/users',json={'username':'member','password':'another-strong-password'},headers=headers).status_code,201)
        member=self.app.test_client();token=member.get('/api/v1/auth/session').get_json()['csrf_token']
        self.assertEqual(member.post('/api/v1/auth/login',json={'username':'member','password':'another-strong-password'},headers={'X-CSRFToken':token}).status_code,200)
        token=member.get('/api/v1/auth/session').get_json()['csrf_token']
        self.assertFalse(member.post(path,json=scope,headers={'X-CSRFToken':token}).get_json()['configured'])
        reopened=create_gateway(self.tmp.name,self.core.server_address).test_client()
        reopened_token=reopened.get('/api/v1/auth/session').get_json()['csrf_token']
        self.assertEqual(reopened.post('/api/v1/auth/login',json={'username':'admin','password':'a-strong-passphrase'},headers={'X-CSRFToken':reopened_token}).status_code,200)
        reopened_token=reopened.get('/api/v1/auth/session').get_json()['csrf_token']
        self.assertEqual(reopened.post(path,json=scope,headers={'X-CSRFToken':reopened_token}).get_json()['token'],secret)
        self.assertEqual(self.client.delete(path,json=scope,headers=headers).status_code,200)
        self.assertFalse(self.client.post(path,json=scope,headers=headers).get_json()['configured'])

    def test_graph_library_requires_sign_in_and_is_shared(self):
        self.assertEqual(self.client.get('/api/v1/validator-library').status_code,401)
        data={'username':'admin','password':'a-strong-passphrase','registration_policy':'admin'}
        self.assertEqual(self.client.post('/api/v1/auth/setup',json=data,headers={'X-CSRFToken':self.csrf()}).status_code,201)
        headers={'X-CSRFToken':self.csrf()}
        self.assertEqual(self.client.post('/api/v1/auth/users',json={'username':'member','password':'another-strong-password'},headers=headers).status_code,201)
        graph={'graph':1,'steps':[],'edges':[]}
        created=self.client.post('/api/v1/validator-library',json={'name':'Shared','definition':graph},headers=headers)
        self.assertEqual(created.status_code,201)
        member=self.app.test_client();token=member.get('/api/v1/auth/session').get_json()['csrf_token']
        self.assertEqual(member.post('/api/v1/auth/login',json={'username':'member','password':'another-strong-password'},headers={'X-CSRFToken':token}).status_code,200)
        self.assertEqual(member.get('/api/v1/validator-library').get_json()['graphs'][0]['name'],'Shared')
        self.assertEqual(member.get('/api/v1/validator-library/'+str(created.get_json()['id'])).get_json()['definition'],graph)

    def test_admin_policy_and_members(self):
        data={'username':'admin','password':'a-strong-passphrase','registration_policy':'admin'}
        self.assertEqual(self.client.post('/api/v1/auth/setup',json=data,headers={'X-CSRFToken':self.csrf()}).status_code,201)
        headers={'X-CSRFToken':self.csrf()}
        created=self.client.post('/api/v1/auth/users',json={'username':'member','password':'another-strong-password'},headers=headers)
        self.assertEqual(created.status_code,201)
        uid=created.get_json()['user']['id']
        self.assertEqual(self.client.put(f'/api/v1/auth/users/{uid}',json={'enabled':False},headers=headers).status_code,200)
        self.assertEqual(self.client.put(f'/api/v1/auth/users/{uid}',json={'enabled':True},headers=headers).status_code,200)
        self.assertEqual(self.client.put('/api/v1/auth/policy',json={'registration_policy':'open'},headers=headers).status_code,200)
        self.assertEqual(self.client.get('/api/v1/auth/policy').get_json()['registration_policy'],'open')
        member=self.app.test_client();token=member.get('/api/v1/auth/session').get_json()['csrf_token']
        self.assertEqual(member.post('/api/v1/auth/login',json={'username':'member','password':'another-strong-password'},headers={'X-CSRFToken':token}).status_code,200)
        token=member.get('/api/v1/auth/session').get_json()['csrf_token']
        self.assertEqual(member.put('/api/v1/settings/gpu',json={'max_sequence_length':512},headers={'X-CSRFToken':token}).status_code,403)
        self.assertEqual(member.put('/api/v1/auth/password-policy',json={'min_length':1},headers={'X-CSRFToken':token}).status_code,403)
        self.assertEqual(self.client.put(f'/api/v1/auth/users/{uid}',json={'enabled':False},headers=headers).status_code,200)
        self.assertEqual(member.get('/api/v1/projects').status_code,401)
    def test_password_change_revokes_other_sessions(self):
        data={'username':'admin','password':'a-strong-passphrase','registration_policy':'single'}
        self.assertEqual(self.client.post('/api/v1/auth/setup',json=data,headers={'X-CSRFToken':self.csrf()}).status_code,201)
        other=self.app.test_client(); token=other.get('/api/v1/auth/session').get_json()['csrf_token']
        self.assertEqual(other.post('/api/v1/auth/login',json={'username':'admin','password':'a-strong-passphrase'},headers={'X-CSRFToken':token}).status_code,200)
        self.assertEqual(self.client.post('/api/v1/auth/password',json={'current_password':'a-strong-passphrase','new_password':'a-different-strong-passphrase'},headers={'X-CSRFToken':self.csrf()}).status_code,200)
        self.assertEqual(other.get('/api/v1/projects').status_code,401)
        self.assertEqual(self.client.get('/api/v1/projects').status_code,200)

    def test_optional_password_rules_do_not_block_existing_login(self):
        data={'username':'admin','password':'','registration_policy':'admin'}
        self.assertEqual(self.client.post('/api/v1/auth/setup',json=data,headers={'X-CSRFToken':self.csrf()}).status_code,201)
        rules={'min_length':8,'max_length':20,'require_uppercase':True,'require_lowercase':True,'require_number':True,'require_symbol':True}
        headers={'X-CSRFToken':self.csrf()}
        self.assertEqual(self.client.put('/api/v1/auth/password-policy',json=rules,headers=headers).status_code,200)
        for password in ('short','lowercase1!','UPPERCASE1!','NoNumbers!','NoSymbol1'):
            response=self.client.post('/api/v1/auth/users',json={'username':'candidate','password':password},headers=headers)
            self.assertEqual(response.status_code,400)
        self.assertEqual(self.client.post('/api/v1/auth/users',json={'username':'candidate','password':'Allowed1!'},headers=headers).status_code,201)
        self.assertEqual(self.client.post('/api/v1/auth/logout',json={},headers=headers).status_code,200)
        self.assertEqual(self.client.post('/api/v1/auth/login',json={'username':'admin','password':''},headers={'X-CSRFToken':self.csrf()}).status_code,200)
        self.assertEqual(self.client.post('/api/v1/auth/password',json={'current_password':'','new_password':'short'},headers={'X-CSRFToken':self.csrf()}).status_code,400)
        rules.update(min_length=0,max_length=0,require_uppercase=False,require_lowercase=False,require_number=False,require_symbol=False)
        self.assertEqual(self.client.put('/api/v1/auth/password-policy',json=rules,headers={'X-CSRFToken':self.csrf()}).status_code,200)
        long_password='x'*1100
        self.assertEqual(self.client.post('/api/v1/auth/users',json={'username':'longpass','password':long_password},headers={'X-CSRFToken':self.csrf()}).status_code,201)
