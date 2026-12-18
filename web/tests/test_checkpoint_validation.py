import importlib.util
import json
import random
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('checkpoint_validation', ROOT/'worker/nvidia/checkpoint_validation.py')
checks=importlib.util.module_from_spec(spec);spec.loader.exec_module(checks)

class FakeTorch:
    class OutOfMemoryError(Exception): pass
    def __init__(self):self.rng='original'
    def get_rng_state(self):return self.rng
    def set_rng_state(self,value):self.rng=value

class FakeModel:
    def __init__(self):self.training=True;self.config=SimpleNamespace(use_cache=False)
    def train(self):self.training=True
    def eval(self):self.training=False

class CheckpointValidationTest(unittest.TestCase):
    def job(self):
        return {'dataset':[{'split':'train','example':{'input':'train','output':'no'}},{'split':'valid','example':{'id':7,'input':'question','output':'reference'}}], 'system_prompt':'system', 'checkpoint_validation':{'samples':1,'every':1,'definition':{'graph':1,'steps':[],'edges':[]}}}
    def test_observational_check_restores_rng_and_training_mode(self):
        torch=FakeTorch();model=FakeModel();before=random.getstate()
        def generate(t,m,tokenizer,prompt,system,device):
            self.assertFalse(m.training);self.assertTrue(m.config.use_cache);self.assertEqual(prompt,'question');t.rng='changed';random.random();return 'response'
        def invoke(command,**kwargs):
            payload=json.loads(kwargs['input']);self.assertEqual(payload['examples'][0]['reference'],'reference');self.assertEqual(command[0],'node')
            return SimpleNamespace(returncode=0,stdout=json.dumps({'counts':{'pass':1,'fail':0,'metric':0,'error':0,'skipped':0},'mean':None,'examples':[{'example_id':7,'status':'pass','output':'response'}]}))
        event=checks.run_checkpoint(torch,model,None,self.job(),'cpu',60,generate=generate,invoke=invoke)
        self.assertEqual((event['step'],event['counts']['pass'],event['samples']),(60,1,1));self.assertEqual(torch.rng,'original');self.assertTrue(model.training);self.assertFalse(model.config.use_cache);self.assertEqual(random.getstate(),before)
    def test_runtime_failure_is_reported_without_raising(self):
        torch=FakeTorch();model=FakeModel()
        def invoke(*args,**kwargs):raise subprocess.TimeoutExpired('node',120)
        event=checks.run_checkpoint(torch,model,None,self.job(),'cpu',10,generate=lambda *args:'response',invoke=invoke)
        self.assertIn('timed out',event['error']);self.assertTrue(model.training);self.assertEqual(torch.rng,'original')
    def test_generation_failure_is_counted_and_graph_is_not_called(self):
        torch=FakeTorch();model=FakeModel()
        def generate(*args):raise ValueError('bad input')
        def invoke(*args,**kwargs):raise AssertionError('No graph call is needed')
        event=checks.run_checkpoint(torch,model,None,self.job(),'cpu',3,generate=generate,invoke=invoke)
        self.assertEqual(event['counts']['error'],1);self.assertEqual(event['examples'][0]['status'],'error');self.assertTrue(model.training)
    def test_event_is_bounded_before_worker_line_limit(self):
        torch=FakeTorch();model=FakeModel()
        def invoke(*args,**kwargs):
            return SimpleNamespace(returncode=0,stdout=json.dumps({'counts':{'pass':1,'fail':0,'metric':0,'error':0,'skipped':0},'mean':None,'nodes':[[str(i)*60,1,0,0,0,0,None] for i in range(30)],'examples':[{'example_id':7,'status':'pass','output':'x'*2000}]}))
        event=checks.run_checkpoint(torch,model,None,self.job(),'cpu',3,generate=lambda *args:'response',invoke=invoke)
        self.assertLessEqual(len(json.dumps(event,ensure_ascii=False)),3800);self.assertEqual(event['counts']['pass'],1)

    def test_browser_and_worker_engines_match(self):
        for name in ('validator-engine.js','validator-values.js','validator-math.js','inference-presets.js'):
            self.assertEqual((ROOT/'web/frontend/src'/name).read_bytes(),(ROOT/'worker/nvidia/validator_runtime'/name).read_bytes(),name)
