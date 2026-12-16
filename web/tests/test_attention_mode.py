import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace
from llmtron.training_options import advanced_options

spec=importlib.util.spec_from_file_location('attention_trainer',Path(__file__).resolve().parents[2]/'worker/nvidia/train.py')
trainer=importlib.util.module_from_spec(spec);spec.loader.exec_module(trainer)

class AttentionModeTest(unittest.TestCase):
    def test_auto_selects_recommended_gemma_and_preserves_other_models(self):
        gemma=SimpleNamespace(model_type='gemma3_text');other=SimpleNamespace(model_type='llama')
        self.assertEqual(trainer.resolve_attention({'attention_implementation':'auto'},gemma),'eager')
        self.assertEqual(trainer.resolve_attention({'attention_implementation':'auto'},other),'sdpa')
        self.assertEqual(trainer.resolve_attention({},gemma),'sdpa')
        self.assertEqual(trainer.resolve_attention({'attention_implementation':'sdpa'},gemma),'sdpa')
        self.assertEqual(trainer.resolve_attention({'attention_implementation':'eager'},other),'eager')

    def test_api_rejects_invalid_modes_and_keeps_legacy_default(self):
        self.assertEqual(advanced_options({'settings_version':2},10)['attention_implementation'],'sdpa')
        self.assertEqual(advanced_options({'settings_version':2,'attention_implementation':'auto'},10)['attention_implementation'],'auto')
        with self.assertRaises(ValueError): advanced_options({'settings_version':2,'attention_implementation':'invalid'},10)
