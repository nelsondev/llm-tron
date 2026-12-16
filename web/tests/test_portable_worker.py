import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from llmtron import tasks
from llmtron.store import database
import tempfile
import os

class PortableTests(unittest.TestCase):
    def test_fresh_install_does_not_preverify_any_model(self):
        with tempfile.TemporaryDirectory() as tmp, database(Path(tmp)/'db') as db:
            tasks.install(db)
            self.assertEqual(db.execute('SELECT count(*) FROM model_catalog').fetchone()[0], 0)

    def test_device_detection_uses_torch_without_vendor_cli(self):
        cuda=types.SimpleNamespace(is_available=lambda: True, device_count=lambda:1, mem_get_info=lambda i:(4*1048576,8*1048576), get_device_name=lambda i:'GPU', max_memory_allocated=lambda:12)
        torch=types.SimpleNamespace(cuda=cuda,version=types.SimpleNamespace(hip='6.0',cuda=None),backends=types.SimpleNamespace(mps=None))
        with patch.dict(sys.modules, {'torch':torch}):
            spec=importlib.util.spec_from_file_location('portable_device',Path(__file__).resolve().parents[2]/'worker/nvidia/device.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            self.assertEqual(module.device_name(),'cuda')
            backend,cards=module.gpu_cards()
            self.assertEqual((backend,cards[0]['memory_total_mib'],cards[0]['memory_used_mib']),('rocm',8,4))

    def test_cuda_driver_memory_is_reported_separately_from_runtime_memory(self):
        cuda=types.SimpleNamespace(is_available=lambda:True,device_count=lambda:1,mem_get_info=lambda i:(7*1048576,8*1048576),get_device_name=lambda i:'GPU')
        torch=types.SimpleNamespace(cuda=cuda,version=types.SimpleNamespace(hip=None,cuda='12.4'))
        with patch.dict(sys.modules, {'torch':torch}):
            spec=importlib.util.spec_from_file_location('cuda_device_test',Path(__file__).resolve().parents[2]/'worker/nvidia/device.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            with patch.object(module,'prepare_cuda_linker'),patch.object(module.subprocess,'run',return_value=types.SimpleNamespace(stdout='GPU, 8192, 7800\n')):
                backend,cards=module.gpu_cards()
            self.assertEqual(backend,'cuda')
            self.assertEqual(cards[0]['memory_used_mib'],1)
            self.assertEqual(cards[0]['memory_system_used_mib'],7800)
            self.assertEqual(cards[0]['memory_system_total_mib'],8192)

    def test_automatic_cuda_allocator_limit_is_bounded_and_configurable(self):
        calls=[]
        cuda=types.SimpleNamespace(set_per_process_memory_fraction=lambda value:calls.append(value))
        torch=types.SimpleNamespace(cuda=cuda,version=types.SimpleNamespace(hip=None))
        with patch.dict(sys.modules,{'torch':torch}),patch.dict(os.environ,{},clear=True):
            spec=importlib.util.spec_from_file_location('memory_limit_device',Path(__file__).resolve().parents[2]/'worker/nvidia/device.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            self.assertIsNone(module.configure_auto_cuda_memory_limit('cuda',False))
            self.assertIsNone(module.configure_auto_cuda_memory_limit('xpu',True))
            self.assertEqual(module.configure_auto_cuda_memory_limit('cuda',True),1.0)
            with patch.dict(os.environ,{'LLM_TRON_CUDA_MEMORY_FRACTION':'0.6'}):
                self.assertEqual(module.configure_auto_cuda_memory_limit('cuda',True),.6)
            for invalid in ('nan','0','1.1','invalid'):
                with patch.dict(os.environ,{'LLM_TRON_CUDA_MEMORY_FRACTION':invalid}),self.assertRaises(ValueError):
                    module.configure_auto_cuda_memory_limit('cuda',True)
            self.assertEqual(calls,[1.0,.6])

    def test_intel_backend_and_selection(self):
        cuda=types.SimpleNamespace(is_available=lambda: False)
        xpu=types.SimpleNamespace(is_available=lambda: True,device_count=lambda:1,mem_get_info=lambda i:(6*1048576,8*1048576),get_device_name=lambda i:'Intel GPU',max_memory_allocated=lambda:42)
        torch=types.SimpleNamespace(cuda=cuda,xpu=xpu,version=types.SimpleNamespace(hip=None,cuda=None))
        with patch.dict(sys.modules, {'torch':torch}), patch.dict(os.environ, {'LLM_TRON_DEVICE':'xpu'}):
            spec=importlib.util.spec_from_file_location('portable_device_xpu',Path(__file__).resolve().parents[2]/'worker/nvidia/device.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            self.assertEqual(module.device_name(),'xpu')
            self.assertEqual(module.gpu_cards()[0], 'xpu')
            self.assertEqual(module.peak_memory(),42)
            with patch.dict(os.environ, {'LLM_TRON_DEVICE':'rocm'}):
                with self.assertRaisesRegex(RuntimeError, 'rocm'):
                    module.device_name()
