import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('trainer', Path(__file__).resolve().parents[2] / 'worker/nvidia/train.py')
trainer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trainer)


class TrainerValidationTest(unittest.TestCase):
    def test_test_examples_are_rejected(self):
        job = {'model': trainer.MODEL, 'revision': trainer.REVISION, 'dataset': [{'split': 'test', 'example': {'input': 'a', 'output': 'b'}}]}
        with self.assertRaises(ValueError):
            trainer.validate_job(job)

    def test_requires_train_and_validation(self):
        example = {'input': 'a', 'output': 'b'}
        job = {'model': trainer.MODEL, 'revision': trainer.REVISION, 'dataset': [{'split': 'train', 'example': example}, {'split': 'valid', 'example': example}]}
        self.assertEqual(len(trainer.validate_job(job)), 2)
        job['revision'] = 'main'
        with self.assertRaises(ValueError):
            trainer.validate_job(job)

class PromptEncodingTest(unittest.TestCase):
    def test_preserves_system_prompt_and_masks_only_prompt(self):
        class Tokenizer:
            def __init__(self): self.calls=[]
            def apply_chat_template(self, messages, tokenize, add_generation_prompt):
                self.calls.append(messages)
                prefix=[1,2,3,4]
                return prefix if add_generation_prompt else prefix+[5,6]
        tokenizer=Tokenizer()
        rows=[{'split':'train','example':{'id':1,'input':'recipe','output':'answer'}}]
        encoded,lengths,over=trainer.encode_examples(tokenizer,rows,'complete system',10)
        self.assertEqual([m['role'] for m in tokenizer.calls[1]],['system','user','assistant'])
        self.assertEqual(tokenizer.calls[1][0]['content'],'complete system')
        self.assertEqual(tokenizer.calls[1][-1]['content'],'answer')
        self.assertEqual(encoded['train'][0][1],[-100,-100,-100,-100,5,6])
        self.assertEqual(lengths,[6]);self.assertEqual(over,[])
        encoded,lengths,over=trainer.encode_examples(tokenizer,rows,'complete system',5)
        self.assertEqual(encoded['train'],[])
        self.assertEqual(over,[{'id':1,'split':'train','tokens':6}])
