import contextlib
import importlib.util
import importlib.metadata
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

try:
    import torch
    import safetensors
    importlib.metadata.version('transformers')
    importlib.metadata.version('peft')
except (ImportError, importlib.metadata.PackageNotFoundError):
    raise unittest.SkipTest('Worker training dependencies are not installed in this runtime')

WORKER = Path(__file__).resolve().parents[2]/'worker/nvidia'
sys.path.insert(0,str(WORKER))
spec=importlib.util.spec_from_file_location('advanced_trainer',WORKER/'train.py')
trainer=importlib.util.module_from_spec(spec);spec.loader.exec_module(trainer)


class TinyModel(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.weight=torch.nn.Parameter(torch.tensor(0.5))
    def forward(self,input_ids,labels,attention_mask=None):
        mask=labels.ne(-100)
        loss=((self.weight*input_ids[mask].float()-labels[mask].float())**2).mean()
        return SimpleNamespace(loss=loss)
    def save_pretrained(self,folder,safe_serialization=True):
        from safetensors.torch import save_file
        folder=Path(folder); folder.mkdir(parents=True,exist_ok=True)
        (folder/'adapter_config.json').write_text('{}')
        save_file({'weight':self.weight.detach().reshape(1).contiguous()},str(folder/'adapter_model.safetensors'))


class AdvancedTrainingTest(unittest.TestCase):
    def test_checkpoint_graph_checks_are_observational_and_run_at_final_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/'output';output.mkdir()
            examples=[([1,2,3],[-100,2,3]) for _ in range(10)]
            valid=[([1,2,3],[-100,2,3]) for _ in range(2)]
            settings={'settings_version':2,'budget_mode':'epochs','epochs':3,'steps':6,'batch_size':2,
                      'gradient_accumulation_steps':4,'lora_rank':2,'lora_alpha':4,'lora_dropout':.05,
                      'learning_rate':.0001,'weight_decay':.01,'scheduler':'cosine','warmup_ratio':.05,
                      'eval_interval':2,'checkpoint_policy':'best_latest','seed':42}
            job={'model':'example/model','revision':'a'*40,'max_seq_length':512,'system_prompt':'','checkpoint_validation':{'every':2}}
            def observation(*args):return {'event':'validator_checkpoint','step':args[-1],'counts':{'pass':1}}
            stream=io.StringIO()
            with patch('device.memory_metrics',return_value={'gpu_peak_bytes':0}),patch('checkpoint_validation.run_checkpoint',side_effect=observation) as run_check,contextlib.redirect_stdout(stream):
                trainer.train_advanced(torch,TinyModel(),SimpleNamespace(pad_token_id=0,eos_token_id=1),{'train':examples,'valid':valid},settings,'cpu',output,job,[])
            self.assertEqual([call.args[-1] for call in run_check.call_args_list],[4,6])
            self.assertEqual(json.loads((output/'manifest.json').read_text())['steps'],6)
            self.assertEqual(sum('validator_checkpoint' in line for line in stream.getvalue().splitlines()),2)

    def test_checkpoint_graph_runtime_failure_does_not_abort_training(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/'output';output.mkdir()
            samples=[([1,2,3],[-100,2,3]) for _ in range(4)]
            settings={'settings_version':2,'budget_mode':'epochs','epochs':1,'steps':2,'batch_size':2,
                      'gradient_accumulation_steps':1,'lora_rank':2,'lora_alpha':4,'lora_dropout':.05,
                      'learning_rate':.0001,'weight_decay':.01,'scheduler':'constant','warmup_ratio':0,
                      'eval_interval':1,'checkpoint_policy':'best_latest','seed':42}
            job={'model':'example/model','revision':'a'*40,'max_seq_length':512,'system_prompt':'','checkpoint_validation':{'every':1}}
            stream=io.StringIO()
            with patch('device.memory_metrics',return_value={'gpu_peak_bytes':0}),patch('checkpoint_validation.run_checkpoint',side_effect=RuntimeError('unavailable')),contextlib.redirect_stdout(stream):
                trainer.train_advanced(torch,TinyModel(),SimpleNamespace(pad_token_id=0,eos_token_id=1),{'train':samples,'valid':samples[:1]},settings,'cpu',output,job,[])
            self.assertEqual(json.loads((output/'manifest.json').read_text())['steps'],2)
            self.assertEqual(sum('validator_checkpoint' in line for line in stream.getvalue().splitlines()),2)

    def test_epochs_accumulation_checkpoints_and_best_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/'output';output.mkdir()
            examples=[([1,2,3],[-100,2,3]) for _ in range(10)]
            valid=[([1,2,3],[-100,2,3]) for _ in range(2)]
            settings={'settings_version':2,'budget_mode':'epochs','epochs':3,'steps':6,'batch_size':2,
                      'gradient_accumulation_steps':4,'lora_rank':2,'lora_alpha':4,'lora_dropout':.05,
                      'learning_rate':.0001,'weight_decay':.01,'scheduler':'cosine','warmup_ratio':.05,
                      'eval_interval':2,'checkpoint_policy':'best_latest','seed':42}
            job={'model':'example/model','revision':'a'*40,'max_seq_length':512,'system_prompt':''}
            stream=io.StringIO()
            with patch('device.memory_metrics',return_value={'gpu_peak_bytes':0}),contextlib.redirect_stdout(stream):
                trainer.train_advanced(torch,TinyModel(),SimpleNamespace(pad_token_id=0,eos_token_id=1),{'train':examples,'valid':valid},settings,'cpu',output,job,[])
            manifest=json.loads((output/'manifest.json').read_text())
            state=json.loads((output/'checkpoint-state.json').read_text())
            self.assertEqual(manifest['steps'],6)
            self.assertEqual(state['latest_step'],6)
            self.assertIn(state['best_step'],(2,4,6))
            self.assertEqual(manifest['selected_checkpoint'],state['best_step'])
            self.assertTrue((output/'adapter'/'adapter_model.safetensors').is_file())
            events=[json.loads(line) for line in stream.getvalue().splitlines()]
            self.assertEqual([e['step'] for e in events if 'loss' in e],[1,2,3,4,5,6])
            self.assertEqual([e['step'] for e in events if e.get('event')=='checkpoint'],[2,4,6])

    def test_auto_batch_retries_and_preserves_effective_batch(self):
        class OOMModel(TinyModel):
            def __init__(self): super().__init__(); self.seen=[]
            def forward(self,input_ids,labels,attention_mask=None):
                self.seen.append(len(input_ids))
                if len(input_ids)>1 and self.seen.count(2)==2: raise torch.OutOfMemoryError('synthetic OOM after a partial backward')
                return super().forward(input_ids,labels,attention_mask)
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/'output';output.mkdir();model=OOMModel()
            examples=[([1,2,3],[-100,2,3]) for _ in range(4)]
            settings={'settings_version':2,'budget_mode':'steps','epochs':1,'steps':2,'batch_size':2,
                      'gradient_accumulation_steps':2,'lora_rank':2,'lora_alpha':4,'lora_dropout':.05,
                      'learning_rate':.0001,'weight_decay':.01,'scheduler':'constant','warmup_ratio':0,
                      'eval_interval':2,'checkpoint_policy':'best_latest','seed':42,'auto_batch_size':True}
            job={'model':'example/model','revision':'a'*40,'max_seq_length':512,'system_prompt':''}
            stream=io.StringIO()
            with patch('device.memory_metrics',return_value={'gpu_peak_bytes':0}),contextlib.redirect_stdout(stream):
                trainer.train_advanced(torch,model,SimpleNamespace(pad_token_id=0,eos_token_id=1),{'train':examples,'valid':examples[:1]},settings,'cpu',output,job,[])
            events=[json.loads(line) for line in stream.getvalue().splitlines()]
            reduced=next(e for e in events if e.get('event')=='batch_size_reduced')
            self.assertEqual((reduced['batch_size'],reduced['effective_batch_size']),(1,4))
            self.assertEqual(json.loads((output/'manifest.json').read_text())['final_microbatch_size'],1)
            self.assertEqual(model.seen.count(2),2)
            self.assertEqual(model.seen.count(1),9) # Eight training examples plus validation.
            baseline=TinyModel();baseline_output=Path(tmp)/'baseline';baseline_output.mkdir()
            baseline_settings={**settings,'batch_size':1,'gradient_accumulation_steps':4,'auto_batch_size':False}
            with patch('device.memory_metrics',return_value={'gpu_peak_bytes':0}),contextlib.redirect_stdout(io.StringIO()):
                trainer.train_advanced(torch,baseline,SimpleNamespace(pad_token_id=0,eos_token_id=1),{'train':examples,'valid':examples[:1]},baseline_settings,'cpu',baseline_output,job,[])
            self.assertTrue(torch.allclose(model.weight,baseline.weight,rtol=1e-6,atol=1e-7))

    def test_early_stopping_keeps_best_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/'output';output.mkdir()
            examples=[([1,2,3],[-100,2,3]) for _ in range(4)]
            settings={'settings_version':2,'budget_mode':'steps','epochs':1,'steps':8,'batch_size':1,
                      'gradient_accumulation_steps':1,'lora_rank':2,'lora_alpha':4,'lora_dropout':.05,
                      'learning_rate':.0001,'weight_decay':.01,'scheduler':'constant','warmup_ratio':0,
                      'eval_interval':1,'checkpoint_policy':'all','seed':42,'early_stopping_patience':2,'early_stopping_min_delta':0}
            job={'model':'example/model','revision':'a'*40,'max_seq_length':512,'system_prompt':''}
            with patch('device.memory_metrics',return_value={'gpu_peak_bytes':0}),patch.object(trainer,'evaluate',side_effect=[1.0,.9,.91,.92]),contextlib.redirect_stdout(io.StringIO()):
                trainer.train_advanced(torch,TinyModel(),SimpleNamespace(pad_token_id=0,eos_token_id=1),{'train':examples,'valid':examples[:1]},settings,'cpu',output,job,[])
            manifest=json.loads((output/'manifest.json').read_text())
            self.assertTrue(manifest['stopped_early']);self.assertEqual(manifest['completed_steps'],4)
            self.assertEqual(manifest['selected_checkpoint'],2);self.assertEqual(manifest['validation_loss'],.9)

    def test_checkpoint_retention_uploads_before_pruning_and_keeps_local_pair(self):
        from safetensors.torch import save_file
        import os
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); token=root/'token';token.write_text('test')
            with patch.dict(os.environ,{'LLM_TRON_URL':'http://example.invalid','LLM_TRON_TOKEN_FILE':str(token),'LLM_TRON_WORK_DIR':str(root)}):
                spec=importlib.util.spec_from_file_location('retention_runner',WORKER/'runner.py')
                runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
            job=root/'run';output=job/'output';output.mkdir(parents=True)
            (job/'job.json').write_text(json.dumps({'settings':{'settings_version':2,'checkpoint_policy':'best_latest'}}))
            (output/'checkpoint-state.json').write_text(json.dumps({'best_step':2,'latest_step':6}))
            for step in (2,4,6):
                folder=output/f'checkpoint-{step}';folder.mkdir()
                (folder/'adapter_config.json').write_text('{}')
                save_file({'weight':torch.tensor([step])},str(folder/'adapter_model.safetensors'))
            calls=[]
            with patch.object(runner,'report',side_effect=lambda attempt,lease,action,**kwargs:calls.append((action,kwargs))):
                runner.upload_artifacts(1,'lease',job)
            self.assertEqual(calls[-1][0],'prune')
            self.assertEqual(calls[-1][1]['keep'],['checkpoint-2','checkpoint-6'])
            self.assertEqual(len([c for c in calls if c[0]=='artifact']),4)
            runner.cleanup_checkpoints(job)
            self.assertTrue((output/'checkpoint-2').exists())
            self.assertFalse((output/'checkpoint-4').exists())
            self.assertTrue((output/'checkpoint-6').exists())

    def test_missing_retained_checkpoint_never_prunes(self):
        import os
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); token=root/'token';token.write_text('test')
            with patch.dict(os.environ,{'LLM_TRON_URL':'http://example.invalid','LLM_TRON_TOKEN_FILE':str(token),'LLM_TRON_WORK_DIR':str(root)}):
                spec=importlib.util.spec_from_file_location('retention_runner_missing',WORKER/'runner.py')
                runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
            job=root/'run';output=job/'output';output.mkdir(parents=True)
            (job/'job.json').write_text(json.dumps({'settings':{'settings_version':2,'checkpoint_policy':'best_latest'}}))
            (output/'checkpoint-state.json').write_text(json.dumps({'best_step':2,'latest_step':6}))
            with patch.object(runner,'report') as report:
                with self.assertRaisesRegex(RuntimeError,'incomplete'): runner.upload_artifacts(1,'lease',job)
                self.assertFalse(any(call.args[2]=='prune' for call in report.call_args_list))


if __name__ == '__main__': unittest.main()
