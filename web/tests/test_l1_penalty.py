import importlib.util
import unittest
from pathlib import Path

try:
    import torch
except ImportError:
    raise unittest.SkipTest('PyTorch is not installed')

spec=importlib.util.spec_from_file_location('l1_trainer',Path(__file__).resolve().parents[2]/'worker/nvidia/train.py')
trainer=importlib.util.module_from_spec(spec); spec.loader.exec_module(trainer)

class L1PenaltyTest(unittest.TestCase):
    def test_adds_gradient_once_and_excludes_frozen_weights(self):
        model=torch.nn.Module()
        model.adapter=torch.nn.Parameter(torch.tensor([2.,-3.]))
        model.frozen=torch.nn.Parameter(torch.tensor([100.]),requires_grad=False)
        (model.adapter.sum()*2).backward()
        trainer.add_adapter_penalty(torch,model,.1,.01)
        torch.testing.assert_close(model.adapter.grad,torch.tensor([2.14,1.84]))
        self.assertIsNone(model.frozen.grad)

    def test_zero_penalty_does_not_change_existing_gradients(self):
        model=torch.nn.Linear(1,1,bias=False)
        model.weight.grad=torch.ones_like(model.weight)
        trainer.add_adapter_penalty(torch,model,0,0)
        torch.testing.assert_close(model.weight.grad,torch.ones_like(model.weight))

    def test_penalty_applied_once_for_accumulated_microbatches(self):
        import contextlib
        import io
        import sys
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import patch
        worker=Path(__file__).resolve().parents[2]/'worker/nvidia'
        if str(worker) not in sys.path: sys.path.insert(0,str(worker))
        class Model(torch.nn.Module):
            def __init__(self):
                super().__init__(); self.weight=torch.nn.Parameter(torch.tensor(0.5))
            def forward(self,input_ids,labels,attention_mask=None):
                return SimpleNamespace(loss=(self.weight-0.5).square())
            def save_pretrained(self,folder,safe_serialization=True):
                Path(folder).mkdir(parents=True,exist_ok=True)
        settings={'steps':1,'learning_rate':.0001,'weight_decay':0,'warmup_ratio':0,'scheduler':'constant',
                  'batch_size':1,'gradient_accumulation_steps':4,'budget_mode':'steps','seed':1,
                  'eval_interval':1,'checkpoint_policy':'best_latest','l1_regularization':.1,'l2_regularization':.2}
        data=[([1,2],[-100,2])]
        model=Model(); observed=[]; original_step=torch.optim.AdamW.step
        def capture(optimizer,*args,**kwargs):
            observed.append(model.weight.grad.detach().item())
            return original_step(optimizer,*args,**kwargs)
        with tempfile.TemporaryDirectory() as tmp, patch('device.memory_metrics',return_value={'gpu_peak_bytes':0}), patch.object(trainer,'evaluate',return_value=1.0), patch.object(trainer,'write_manifest'), patch.object(torch.optim.AdamW,'step',capture), contextlib.redirect_stdout(io.StringIO()):
            trainer.train_advanced(torch,model,SimpleNamespace(pad_token_id=0,eos_token_id=1),{'train':data,'valid':data},settings,'cpu',Path(tmp),{'max_seq_length':512},[])
        self.assertEqual(len(observed),1)
        self.assertAlmostEqual(observed[0],.3,places=5)
