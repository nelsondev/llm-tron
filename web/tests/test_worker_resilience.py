import importlib.util
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from llmtron import jobs
from llmtron.store import database, digest


class WorkerResilienceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        token = root / 'token'
        token.write_text('test')
        with patch.dict(os.environ, {'LLM_TRON_URL':'http://example.invalid', 'LLM_TRON_TOKEN_FILE':str(token), 'LLM_TRON_WORK_DIR':str(root)}):
            spec = importlib.util.spec_from_file_location('resilient_runner', Path(__file__).resolve().parents[2] / 'worker/nvidia/runner.py')
            self.runner = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.runner)

    def tearDown(self):
        self.tmp.cleanup()

    def test_transient_timeout_retries_the_same_event(self):
        calls = []
        def post(path, payload):
            calls.append((path, payload.copy()))
            if len(calls) == 1:
                raise TimeoutError('timeout after server accepted request')
            return {'ok':True}
        with patch.object(self.runner, 'post', side_effect=post), patch.object(self.runner.time, 'sleep'):
            self.assertEqual(self.runner.report(7,'lease','event',message='step'), {'ok':True})
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(len(calls[0][1]['event_key']), 32)

    def test_training_process_survives_a_transient_event_timeout(self):
        root = Path(self.tmp.name)
        (root/'train.py').write_text('import time\nprint("step", flush=True)\ntime.sleep(0.2)\n')
        calls = []
        failed = False
        def post(path, payload):
            nonlocal failed
            calls.append((path, payload.copy()))
            if path.endswith('/event') and not failed:
                failed = True
                raise TimeoutError('temporary outage')
            return {'state':'running'} if path.endswith('/status') else {'ok':True}
        job = {'attempt_id':1,'lease':'lease','run':{'base_model':'example/model'},'dataset':[]}
        with patch.object(self.runner, 'WORKER_DIR', root), patch.object(self.runner, 'post', side_effect=post), patch.object(self.runner, 'heartbeat'), patch.object(self.runner, 'upload_artifacts'), patch.object(self.runner.os, 'killpg') as kill:
            self.runner.execute(job)
        self.assertTrue(failed)
        self.assertEqual([payload['state'] for path,payload in calls if path.endswith('/update')], ['running','completed'])
        kill.assert_not_called()
        self.assertFalse(self.runner.ACTIVE.exists())

    def test_authorization_errors_are_not_retried(self):
        failure = urllib.error.HTTPError('http://example.invalid', 403, 'forbidden', {}, None)
        with patch.object(self.runner, 'post', side_effect=failure) as post, patch.object(self.runner.time, 'sleep') as sleep:
            with self.assertRaises(urllib.error.HTTPError):
                self.runner.retry_post('/status', {})
        self.assertEqual(post.call_count, 1)
        sleep.assert_not_called()

    def test_retry_window_is_bounded(self):
        with patch.object(self.runner, 'post', side_effect=TimeoutError), patch.object(self.runner.time, 'monotonic', side_effect=[0, 121]), patch.object(self.runner.time, 'sleep') as sleep:
            with self.assertRaises(TimeoutError):
                self.runner.retry_post('/status', {})
        sleep.assert_not_called()

    def test_replayed_event_is_stored_once(self):
        with database(Path(self.tmp.name)/'events.sqlite3') as db:
            jobs.install(db)
            pid = db.execute("INSERT INTO projects(name,description,task_type) VALUES ('p','','text')").lastrowid
            vid = db.execute("INSERT INTO versions(project_id,name,seed,sha256) VALUES (?,'v','1','h')",(pid,)).lastrowid
            rid = db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,?,'r','m','{}','running')",(pid,vid)).lastrowid
            attempt = db.execute("INSERT INTO job_attempts(run_id,lease_hash,state) VALUES (?,?,'running')",(rid,digest('lease'))).lastrowid
            key='a'*32
            jobs.append_event(db,attempt,'lease','step',key)
            jobs.append_event(db,attempt,'lease','step',key)
            jobs.append_event(db,attempt,'lease','legacy')
            jobs.append_event(db,attempt,'lease','legacy')
            self.assertEqual(db.execute('SELECT count(*) FROM job_events WHERE attempt_id=?',(attempt,)).fetchone()[0], 3)
