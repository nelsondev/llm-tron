"""Exercise the worker's chat streamer without loading a model or a GPU."""
import contextlib
import importlib.util
import io
import json
import queue
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import torch

spec=importlib.util.spec_from_file_location('chat_inference',Path(__file__).resolve().parents[2]/'worker/nvidia/inference.py')
inference=importlib.util.module_from_spec(spec);spec.loader.exec_module(inference)

class Streamer:
    def __init__(self,*args,**kwargs): self.queue=queue.Queue()
    def on_finalized_text(self,text,stream_end=False):
        if text:self.queue.put(text)
        if stream_end:self.queue.put(None)
    def __iter__(self):
        while True:
            value=self.queue.get(timeout=5)
            if value is None:return
            yield value

class Tokenizer:
    eos_token_id=22
    def apply_chat_template(self,messages,**kwargs): return torch.tensor([[11]])
    def decode(self,tokens,**kwargs): return 'Hello there'

class Model:
    config=types.SimpleNamespace(max_position_embeddings=4096)
    def to(self,device): return self
    def eval(self): return self
    def generate(self,ids,streamer=None,**kwargs):
        if kwargs.get('disable_compile') is not True: raise AssertionError('Chat must not auto-compile a thread-local CUDA graph')
        streamer.on_finalized_text('Hello ')
        streamer.on_finalized_text('there',stream_end=True)
        return torch.tensor([[11,21,22]])

class ChatStreamTest(unittest.TestCase):
    def test_resident_model_is_reused_for_the_same_revision_and_adapter(self):
        calls=[]
        transformer=types.SimpleNamespace(AutoTokenizer=types.SimpleNamespace(from_pretrained=lambda *a,**k:Tokenizer()),AutoConfig=types.SimpleNamespace(from_pretrained=lambda *a,**k:types.SimpleNamespace()),AutoModelForCausalLM=types.SimpleNamespace(from_pretrained=lambda *a,**k:(calls.append(1) or Model())),TextIteratorStreamer=Streamer)
        device=types.SimpleNamespace(device_name=lambda:'cpu',peak_memory=lambda:0,model_dtype=lambda *a:torch.float32)
        with tempfile.TemporaryDirectory() as tmp,patch.dict(sys.modules,{'transformers':transformer,'device':device,'peft':types.SimpleNamespace(PeftModel=None)}),contextlib.redirect_stdout(io.StringIO()):
            path=Path(tmp);job={'kind':'playground','payload':{'model':'test','revision':'rev','input':'hi','system_prompt':'','messages':[{'role':'user','content':'hi'}]}}
            (path/'job.json').write_text(json.dumps(job))
            try:
                inference.main(path/'job.json',path/'first.json',resident=True)
                inference.main(path/'job.json',path/'second.json',resident=True)
                self.assertEqual(len(calls),1)
                self.assertFalse(json.loads((path/'first.json').read_text())['timings']['model_reused'])
                self.assertTrue(json.loads((path/'second.json').read_text())['timings']['model_reused'])
                job['payload']['revision']='different';(path/'job.json').write_text(json.dumps(job))
                with self.assertRaises(ValueError): inference.main(path/'job.json',path/'third.json',resident=True)
            finally: inference._resident_model=None

    def test_first_fragment_arrives_before_generation_finishes(self):
        import builtins
        emitted=threading.Event()
        class SlowModel(Model):
            def generate(self,ids,streamer=None,**kwargs):
                streamer.on_finalized_text('Hello ')
                if not emitted.wait(2): raise AssertionError('First fragment was buffered until generation finished')
                streamer.on_finalized_text('there',stream_end=True)
                return torch.tensor([[11,21,22]])
        transformer=types.SimpleNamespace(AutoTokenizer=types.SimpleNamespace(from_pretrained=lambda *a,**k:Tokenizer()),AutoConfig=types.SimpleNamespace(from_pretrained=lambda *a,**k:types.SimpleNamespace()),AutoModelForCausalLM=types.SimpleNamespace(from_pretrained=lambda *a,**k:SlowModel()),TextIteratorStreamer=Streamer)
        device=types.SimpleNamespace(device_name=lambda:'cpu',peak_memory=lambda:0,model_dtype=lambda *a:torch.float32)
        original_print=builtins.print
        def observe(*args,**kwargs):
            if args and str(args[0]).startswith('LLM_TRON_CHAT '): emitted.set()
            original_print(*args,**kwargs)
        with tempfile.TemporaryDirectory() as tmp,patch.dict(sys.modules,{'transformers':transformer,'device':device,'peft':types.SimpleNamespace(PeftModel=None)}),contextlib.redirect_stdout(io.StringIO()),patch('builtins.print',side_effect=observe):
            path=Path(tmp);(path/'job.json').write_text(json.dumps({'kind':'playground','payload':{'model':'test','revision':'rev','input':'hi','system_prompt':'','messages':[{'role':'user','content':'hi'}]}}))
            inference.main(path/'job.json',path/'result.json')
            self.assertTrue(emitted.is_set())
            self.assertEqual(json.loads((path/'result.json').read_text())['output'],'Hello there')

    def test_worker_emits_sequenced_fragments_and_final_response(self):
        transformer=types.SimpleNamespace(AutoTokenizer=types.SimpleNamespace(from_pretrained=lambda *a,**k:Tokenizer()),AutoConfig=types.SimpleNamespace(from_pretrained=lambda *a,**k:types.SimpleNamespace()),AutoModelForCausalLM=types.SimpleNamespace(from_pretrained=lambda *a,**k:Model()),TextIteratorStreamer=Streamer)
        device=types.SimpleNamespace(device_name=lambda:'cpu',peak_memory=lambda:0,model_dtype=lambda *a:torch.float32)
        with tempfile.TemporaryDirectory() as tmp,patch.dict(sys.modules,{'transformers':transformer,'device':device,'peft':types.SimpleNamespace(PeftModel=None)}),contextlib.redirect_stdout(io.StringIO()) as log:
            path=Path(tmp); (path/'job.json').write_text(json.dumps({'kind':'playground','payload':{'model':'test','revision':'rev','input':'hi','system_prompt':'','messages':[{'role':'user','content':'hi'}]}}))
            inference.main(path/'job.json',path/'result.json')
            chunks=[json.loads(line.removeprefix('LLM_TRON_CHAT ')) for line in log.getvalue().splitlines() if line.startswith('LLM_TRON_CHAT ')]
            self.assertEqual([chunk['seq'] for chunk in chunks],list(range(1,len(chunks)+1)))
            self.assertEqual(''.join(chunk['text'] for chunk in chunks),'Hello there')
            self.assertEqual(json.loads((path/'result.json').read_text())['output'],'Hello there')
