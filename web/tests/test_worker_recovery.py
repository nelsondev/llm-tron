import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class WorkerRecoveryTest(unittest.TestCase):
    def test_recovers_completed_intent_and_distinguishes_interruption(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); token=root/'token'; token.write_text('test')
            env={'LLM_TRON_URL':'https://example.invalid','LLM_TRON_TOKEN_FILE':str(token),'LLM_TRON_CA_FILE':'/etc/ssl/certs/ca-certificates.crt','LLM_TRON_WORK_DIR':str(root)}
            with patch.dict(os.environ,env):
                spec=importlib.util.spec_from_file_location('runner_under_test',Path(__file__).resolve().parents[2]/'worker/nvidia/runner.py')
                runner=importlib.util.module_from_spec(spec); spec.loader.exec_module(runner)
            for state,intent,expected in [('running','completed','completed'),('running',None,'interrupted'),('cancelling','completed','cancelled')]:
                calls=[]
                def fake_report(attempt,lease,action,**kwargs):
                    calls.append((action,kwargs))
                    return {'state':state}
                with patch.object(runner,'report',fake_report),patch.object(runner,'upload_artifacts') as upload:
                    runner.save_active(1,'lease',intent)
                    runner.recover()
                    self.assertEqual(calls[-1][1]['state'],expected)
                    self.assertFalse(runner.ACTIVE.exists())
                    self.assertEqual(upload.call_args.kwargs['require_adapter'],expected=='completed')
