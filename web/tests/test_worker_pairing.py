import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from llmtron import worker_auth
from llmtron.app import handler_for
from llmtron.gateway import create_gateway
from llmtron.store import database


class PairingTest(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'LLM_TRON_SECURE_COOKIES':'0', 'LLM_TRON_TRAINING_ENABLED':'1', 'LLM_TRON_WORKER_TOKEN':'legacy-worker-secret'})
        self.env.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.path = self.root / 'llm-tron.sqlite3'
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), handler_for(self.path))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.gateway = create_gateway(self.root, self.server.server_address)
        self.client = self.gateway.test_client()

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.tmp.cleanup(); self.env.stop()

    def csrf(self, client=None):
        return (client or self.client).get('/api/v1/auth/session').get_json()['csrf_token']

    def setup_admin(self):
        result = self.client.post('/api/v1/auth/setup', json={'username':'admin','password':'pass','registration_policy':'admin'}, headers={'X-CSRFToken':self.csrf()})
        self.assertEqual(result.status_code, 201)

    def test_admin_pairing_one_use_and_legacy_compatibility(self):
        self.setup_admin()
        response = self.client.post('/api/v1/settings/worker-pairing', json={}, headers={'X-CSRFToken':self.csrf()})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        code = response.get_json()['code']
        pair = self.client.post('/api/v1/worker/pair', json={'code':code})
        self.assertEqual(pair.status_code, 201)
        token = pair.get_json()['token']
        self.assertEqual(self.client.post('/api/v1/worker/pair', json={'code':code}).status_code, 403)
        for secret in (token, 'legacy-worker-secret'):
            self.assertEqual(self.client.post('/api/v1/worker/heartbeat', json={'name':'worker','details':{}}, headers={'Authorization':'Bearer '+secret}).status_code, 200)
        self.assertEqual(self.client.post('/api/v1/worker/heartbeat', json={'name':'worker'}, headers={'Authorization':'Bearer wrong'}).status_code, 401)
        with database(self.path) as db:
            row = db.execute('SELECT token_hash FROM worker_credentials').fetchone()
            self.assertNotEqual(row['token_hash'], token)
            self.assertEqual(row['token_hash'], worker_auth.token_hash(token))

    def test_pairing_works_without_environment_token(self):
        self.setup_admin()
        with patch.dict(os.environ, {'LLM_TRON_WORKER_TOKEN':''}):
            code = self.client.post('/api/v1/settings/worker-pairing', json={}, headers={'X-CSRFToken':self.csrf()}).get_json()['code']
            token = self.client.post('/api/v1/worker/pair', json={'code':code}).get_json()['token']
            self.assertEqual(self.client.post('/api/v1/worker/heartbeat', json={'name':'w'}, headers={'Authorization':'Bearer '+token}).status_code, 200)
            self.assertEqual(self.client.post('/api/v1/worker/heartbeat', json={'name':'w'}, headers={'Authorization':'Bearer legacy-worker-secret'}).status_code, 401)

    def test_admin_can_revoke_paired_credentials_without_affecting_legacy(self):
        self.setup_admin()
        code = self.client.post('/api/v1/settings/worker-pairing', json={}, headers={'X-CSRFToken':self.csrf()}).get_json()['code']
        token = self.client.post('/api/v1/worker/pair', json={'code':code}).get_json()['token']
        credentials = self.client.get('/api/v1/settings/worker-credentials').get_json()['credentials']
        self.assertEqual(len(credentials), 1)
        self.assertNotIn(token, str(credentials))
        self.assertEqual(self.client.delete('/api/v1/settings/worker-credentials/'+credentials[0]['id'], headers={'X-CSRFToken':self.csrf()}).status_code, 200)
        self.assertEqual(self.client.post('/api/v1/worker/heartbeat', json={'name':'w'}, headers={'Authorization':'Bearer '+token}).status_code, 401)
        self.assertEqual(self.client.post('/api/v1/worker/heartbeat', json={'name':'w'}, headers={'Authorization':'Bearer legacy-worker-secret'}).status_code, 200)

    def test_pairing_waits_for_existing_worker_without_consuming_code(self):
        self.setup_admin()
        code = self.client.post('/api/v1/settings/worker-pairing', json={}, headers={'X-CSRFToken':self.csrf()}).get_json()['code']
        self.assertEqual(self.client.post('/api/v1/worker/heartbeat', json={'name':'existing'}, headers={'Authorization':'Bearer legacy-worker-secret'}).status_code, 200)
        self.assertEqual(self.client.post('/api/v1/worker/pair', json={'code':code}).status_code, 409)
        with database(self.path) as db:
            db.execute("UPDATE worker_status SET last_seen=datetime('now','-5 minutes')")
        self.assertEqual(self.client.post('/api/v1/worker/pair', json={'code':code}).status_code, 201)

    def test_revocation_is_blocked_during_queued_work(self):
        self.setup_admin()
        code = self.client.post('/api/v1/settings/worker-pairing', json={}, headers={'X-CSRFToken':self.csrf()}).get_json()['code']
        token = self.client.post('/api/v1/worker/pair', json={'code':code}).get_json()['token']
        credential = self.client.get('/api/v1/settings/worker-credentials').get_json()['credentials'][0]['id']
        with database(self.path) as db:
            db.execute("INSERT INTO projects(name,description,task_type) VALUES ('p','','text')")
            db.execute("INSERT INTO versions(project_id,name,seed,sha256) VALUES (1,'v','1','x')")
            db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (1,1,'r','m','{}','queued')")
        self.assertEqual(self.client.delete('/api/v1/settings/worker-credentials/'+credential, headers={'X-CSRFToken':self.csrf()}).status_code, 409)
        self.assertEqual(self.client.post('/api/v1/worker/heartbeat', json={'name':'w'}, headers={'Authorization':'Bearer '+token}).status_code, 200)

    def test_new_code_invalidates_unconsumed_code(self):
        self.setup_admin()
        first = self.client.post('/api/v1/settings/worker-pairing', json={}, headers={'X-CSRFToken':self.csrf()}).get_json()['code']
        second = self.client.post('/api/v1/settings/worker-pairing', json={}, headers={'X-CSRFToken':self.csrf()}).get_json()['code']
        self.assertEqual(self.client.post('/api/v1/worker/pair', json={'code':first}).status_code, 403)
        self.assertEqual(self.client.post('/api/v1/worker/pair', json={'code':second}).status_code, 201)

    def test_pairing_requires_admin_and_csrf(self):
        self.setup_admin()
        self.assertEqual(self.client.post('/api/v1/settings/worker-pairing', json={}).status_code, 400)
        created = self.client.post('/api/v1/auth/users', json={'username':'member','password':'pass'}, headers={'X-CSRFToken':self.csrf()})
        self.assertEqual(created.status_code, 201)
        member = self.gateway.test_client()
        self.assertEqual(member.post('/api/v1/auth/login', json={'username':'member','password':'pass'}, headers={'X-CSRFToken':self.csrf(member)}).status_code, 200)
        self.assertEqual(member.post('/api/v1/settings/worker-pairing', json={}, headers={'X-CSRFToken':self.csrf(member)}).status_code, 403)

    def test_expiry_and_atomic_single_use(self):
        with database(self.path) as db:
            code, _ = worker_auth.create_pairing(db, now=100)
        with database(self.path) as db:
            self.assertIsNone(worker_auth.redeem_pairing(db, code, now=700))
        with database(self.path) as db:
            code, _ = worker_auth.create_pairing(db)
        def redeem(_):
            with database(self.path) as db:
                return worker_auth.redeem_pairing(db, code)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(redeem, range(2)))
        self.assertEqual(sum(x is not None for x in results), 1)
