import importlib.util
import io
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

    def test_resident_chat_reuses_process_and_replaces_it_for_different_adapter(self):
        root=Path(self.tmp.name)
        (root/'inference.py').write_text('import json,sys\nfrom pathlib import Path\nfor line in sys.stdin:\n r=json.loads(line);Path(r["output"]).write_text("{} ");Path(r["done"]).write_text("0")\n')
        with patch.object(self.runner,'WORKER_DIR',root):
            resident=self.runner.ResidentChat()
            try:
                def run(number,attempt):
                    task={'payload':{'model':'model','revision':'revision','adapter_attempt_id':attempt}}
                    process=resident.start_task(task,root/f'{number}.json',root/f'{number}.out',root/f'{number}.log')
                    self.assertEqual(process.wait(timeout=5),0)
                    return process.pid
                first=run(1,7)
                self.assertEqual(run(2,7),first)
                self.assertNotEqual(run(3,8),first)
            finally: resident.stop()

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

    def test_chat_stream_falls_back_to_http_on_older_gateway(self):
        payload={'lease':'lease','state':'running','progress':{'event':'chat_stream','seq':1,'text':'hello'}}
        rejected=urllib.error.HTTPError('http://example.invalid',400,'unsupported',{},None)
        with patch.object(self.runner,'stream_post',side_effect=rejected),patch.object(self.runner.urllib.request,'urlopen',return_value=io.BytesIO(b'{"state":"running"}')) as http:
            self.assertEqual(self.runner.post('/api/v1/worker/tasks/1/update',payload),{'state':'running'})
        self.assertEqual(http.call_count,1)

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

    def test_paused_training_is_resumed_before_cancellation(self):
        import signal
        root = Path(self.tmp.name)
        (root/'train.py').write_text('import time\nprint("started", flush=True)\ntime.sleep(30)\n')
        statuses=[]
        def post(path, payload):
            if path.endswith('/status'):
                statuses.append(payload.get('paused'))
                return {'state': 'cancelling' if payload.get('paused') else 'running', 'pause_requested': True}
            return {'ok':True}
        job = {'attempt_id':1,'lease':'lease','run':{'base_model':'example/model'},'dataset':[]}
        original_killpg=self.runner.os.killpg
        signals=[]
        def killpg(pid,sig):
            signals.append(sig)
            return original_killpg(pid,sig)
        with patch.object(self.runner, 'WORKER_DIR', root), patch.object(self.runner, 'post', side_effect=post), patch.object(self.runner, 'heartbeat'), patch.object(self.runner, 'upload_artifacts'), patch.object(self.runner.os, 'killpg', side_effect=killpg):
            self.runner.execute(job)
        self.assertIn(True,statuses)
        self.assertEqual(signals[:3], [signal.SIGSTOP, signal.SIGCONT, signal.SIGTERM])

    def test_training_logs_are_batched_and_replayed_safely(self):
        root = Path(self.tmp.name)
        (root/'train.py').write_text('for i in range(250): print(f"step-{i}", flush=True)\n')
        calls = []
        failed = False
        def post(path, payload):
            nonlocal failed
            if path.endswith('/event'):
                calls.append(payload['events'])
                if not failed:
                    failed = True
                    raise TimeoutError('response lost')
            return {'state':'running'} if path.endswith('/status') else {'ok':True}
        job = {'attempt_id':1,'lease':'lease','run':{'base_model':'example/model'},'dataset':[]}
        with patch.object(self.runner, 'WORKER_DIR', root), patch.object(self.runner, 'post', side_effect=post), patch.object(self.runner, 'heartbeat'), patch.object(self.runner, 'upload_artifacts'):
            self.runner.execute(job)
        self.assertEqual(calls[0],calls[1])
        events = [item for batch in calls[1:] for item in batch]
        self.assertEqual(len(events),250)
        self.assertEqual(len({item['event_key'] for item in events}),250)
        self.assertLess(len(calls),10)

    def test_new_worker_falls_back_when_app_does_not_support_batches(self):
        root = Path(self.tmp.name)
        (root/'train.py').write_text('for i in range(5): print(f"step-{i}", flush=True)\n')
        calls = []
        def post(path, payload):
            if path.endswith('/event'):
                calls.append(payload.copy())
                if 'events' in payload:
                    raise urllib.error.HTTPError(path,400,'bad request',{},io.BytesIO(b'{"error":"Invalid event message"}'))
            return {'state':'running'} if path.endswith('/status') else {'ok':True}
        job = {'attempt_id':1,'lease':'lease','run':{'base_model':'example/model'},'dataset':[]}
        with patch.object(self.runner, 'WORKER_DIR', root), patch.object(self.runner, 'post', side_effect=post), patch.object(self.runner, 'heartbeat'), patch.object(self.runner, 'upload_artifacts'):
            self.runner.execute(job)
        self.assertEqual(sum('events' in call for call in calls),1)
        self.assertEqual([call['message'] for call in calls if 'message' in call], [f'step-{i}' for i in range(5)])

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
            batch=[{'message':'a','event_key':'b'*32},{'message':'b','event_key':'c'*32}]
            jobs.append_events(db,attempt,'lease',batch)
            jobs.append_events(db,attempt,'lease',batch)
            self.assertEqual(db.execute('SELECT count(*) FROM job_events WHERE attempt_id=?',(attempt,)).fetchone()[0], 5)
            with self.assertRaises(ValueError): jobs.append_events(db,attempt,'lease',[{'message':'valid'}, {'message':''}])
            self.assertEqual(db.execute('SELECT count(*) FROM job_events WHERE attempt_id=?',(attempt,)).fetchone()[0], 5)
