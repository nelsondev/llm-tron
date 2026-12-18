import os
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
