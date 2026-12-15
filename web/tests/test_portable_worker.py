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

    def test_intel_and_mac_backends_and_selection(self):
        cuda=types.SimpleNamespace(is_available=lambda: False)
        xpu=types.SimpleNamespace(is_available=lambda: True,device_count=lambda:1,mem_get_info=lambda i:(6*1048576,8*1048576),get_device_name=lambda i:'Intel GPU',max_memory_allocated=lambda:42)
        mps=types.SimpleNamespace(is_available=lambda: True)
        torch=types.SimpleNamespace(cuda=cuda,xpu=xpu,version=types.SimpleNamespace(hip=None,cuda=None),backends=types.SimpleNamespace(mps=mps),mps=types.SimpleNamespace(recommended_max_memory=lambda:16*1048576,driver_allocated_memory=lambda:2*1048576))
        with patch.dict(sys.modules, {'torch':torch}), patch.dict(os.environ, {'LLM_TRON_DEVICE':'xpu'}):
            spec=importlib.util.spec_from_file_location('portable_device_xpu',Path(__file__).resolve().parents[2]/'worker/nvidia/device.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            self.assertEqual(module.device_name(),'xpu')
            self.assertEqual(module.gpu_cards()[0], 'xpu')
            self.assertEqual(module.peak_memory(),42)
            with patch.dict(os.environ, {'LLM_TRON_DEVICE':'mps'}):
                self.assertEqual(module.device_name(),'mps')
                backend,cards=module.gpu_cards()
                self.assertEqual(backend,'mps')
                self.assertIsNone(cards[0]['memory_used_mib'])
                self.assertEqual(cards[0]['process_memory_mib'],2)
            with patch.dict(os.environ, {'LLM_TRON_DEVICE':'rocm'}):
                with self.assertRaisesRegex(RuntimeError, 'rocm'):
                    module.device_name()
