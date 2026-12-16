import importlib.util
import math
import unittest
from pathlib import Path
from llmtron.training_options import advanced_options

spec=importlib.util.spec_from_file_location('training_plan',Path(__file__).resolve().parents[2]/'worker/nvidia/training_plan.py')
plan=importlib.util.module_from_spec(spec);spec.loader.exec_module(plan)


class TrainingOptionsTest(unittest.TestCase):
    def options(self, **changes):
        values={'settings_version':2,'budget_mode':'epochs','epochs':3,'steps':10,'batch_size':2,
                'gradient_accumulation_steps':4,'lora_alpha':16,'lora_dropout':.05,'weight_decay':.01,
                'scheduler':'cosine','warmup_ratio':.05,'eval_interval':60,'checkpoint_policy':'best_latest'}
        values.update(changes)
        return advanced_options(values,950)

    def test_epoch_budget_and_worker_validation_agree(self):
        options=self.options()
        self.assertEqual(options['steps'],357)
        plan.validate(options,950)
        with self.assertRaisesRegex(ValueError,'does not match'):
            plan.validate(options,953)
        self.assertIsNone(advanced_options({},950))

    def test_epoch_batches_visit_each_example_once(self):
        options=self.options(epochs=2, batch_size=2, gradient_accumulation_steps=2)
        options=advanced_options({**options,'epochs':2}, 10)
        groups=list(plan.batches(list(range(10)),options,42))
        self.assertEqual(len(groups),6)
        for epoch in (groups[:3],groups[3:]):
            seen=[x for optimizer_batch in epoch for micro in optimizer_batch for x in micro]
            self.assertEqual(sorted(seen),list(range(10)))
        self.assertEqual(groups,list(plan.batches(list(range(10)),options,42)))

    def test_invalid_settings_are_rejected(self):
        for key,value in [('batch_size',0),('gradient_accumulation_steps',33),('warmup_ratio',float('nan')),('scheduler','unknown'),('checkpoint_policy','discard')]:
            with self.subTest(key=key),self.assertRaises(ValueError): self.options(**{key:value})

    def test_auto_training_options_are_validated(self):
        options=self.options(auto_batch_size=True,early_stopping_patience=3,early_stopping_min_delta=.01)
        self.assertTrue(options['auto_batch_size']);self.assertEqual(options['early_stopping_patience'],3)
        self.assertEqual(self.options()['early_stopping_patience'],0)
        for changes in ({'auto_batch_size':'yes'},{'early_stopping_patience':21},{'early_stopping_min_delta':float('nan')}):
            with self.assertRaises(ValueError): self.options(**changes)

    def test_schedule_warms_and_decays(self):
        self.assertLess(plan.lr_multiplier(0,100,5,'cosine'),plan.lr_multiplier(4,100,5,'cosine'))
        self.assertTrue(math.isclose(plan.lr_multiplier(100,100,5,'cosine'),0,abs_tol=1e-12))
        self.assertEqual(plan.lr_multiplier(50,100,0,'constant'),1)
