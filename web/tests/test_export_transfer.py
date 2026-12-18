import base64
import hashlib
import importlib.util
import json
import io
import zipfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys

from llmtron import jobs, tasks, export_transfer, storage_cleanup
from llmtron.store import database, digest


class ExportTransferTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.ctx=database(Path(self.temp.name)/'db.sqlite3');self.db=self.ctx.__enter__();self.addCleanup(self.ctx.__exit__,None,None,None)
        jobs.install(self.db);tasks.install(self.db)
        self.payload={'model':'example/model','revision':'a'*40,'adapter_run_id':3,'adapter_attempt_id':4}
        self.db.execute("INSERT INTO worker_tasks(id,kind,payload,state,lease_hash) VALUES (1,'model_export',?,'running',?)",(json.dumps(self.payload),digest('lease')));self.db.commit()
    def test_chunk_retry_integrity_and_completion(self):
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w',compression=zipfile.ZIP_STORED) as archive:
            archive.writestr('config.json','{}');archive.writestr('tokenizer.json','{}');archive.writestr('model.safetensors','data')
            archive.writestr('llm-tron-manifest.json',json.dumps({'format':'huggingface-transformers-safetensors','base_model':'example/model','base_revision':'a'*40,'adapter_run_id':3,'adapter_attempt_id':4}))
        body=buffer.getvalue();sha=hashlib.sha256(body).hexdigest()
        self.assertEqual(export_transfer.begin(self.db,self.temp.name,1,{'lease':'lease','size':len(body),'sha256':sha})['offset'],0);self.db.commit()
        first={'lease':'lease','offset':0,'content':base64.b64encode(body[:5]).decode()}
        self.assertEqual(export_transfer.chunk(self.db,self.temp.name,1,first)['offset'],5)
        self.assertEqual(export_transfer.chunk(self.db,self.temp.name,1,first)['offset'],5)
        with self.assertRaises(ValueError): export_transfer.chunk(self.db,self.temp.name,1,{**first,'content':base64.b64encode(b'wrong').decode()})
        with self.assertRaises(ValueError): export_transfer.chunk(self.db,self.temp.name,1,{**first,'offset':len(body)+1})
        export_transfer.chunk(self.db,self.temp.name,1,{'lease':'lease','offset':5,'content':base64.b64encode(body[5:]).decode()})
        self.assertEqual(export_transfer.finish(self.db,self.temp.name,1,{'lease':'lease'}),{'ok':True});self.db.commit()
        self.assertEqual(export_transfer.paths(self.temp.name,1)[1].read_bytes(),body)
        self.assertTrue(self.db.execute('SELECT complete FROM model_exports WHERE task_id=1').fetchone()[0])
        self.assertEqual(export_transfer.finish(self.db,self.temp.name,1,{'lease':'lease'}),{'ok':True})
    def test_rejects_archive_with_wrong_provenance_or_unsafe_paths(self):
        for extra in ('wrong-source','unsafe-path'):
            with self.subTest(extra=extra):
                buffer=io.BytesIO()
                with zipfile.ZipFile(buffer,'w',compression=zipfile.ZIP_STORED) as archive:
                    archive.writestr('config.json','{}');archive.writestr('tokenizer.json','{}');archive.writestr('model.safetensors','weights')
                    archive.writestr('llm-tron-manifest.json',json.dumps({'format':'huggingface-transformers-safetensors','base_model':'wrong/model' if extra=='wrong-source' else 'example/model','base_revision':'a'*40,'adapter_run_id':3,'adapter_attempt_id':4}))
                    if extra=='unsafe-path': archive.writestr('../outside','bad')
                body=buffer.getvalue();sha=hashlib.sha256(body).hexdigest()
                export_transfer.begin(self.db,self.temp.name,1,{'lease':'lease','size':len(body),'sha256':sha});self.db.commit()
                export_transfer.chunk(self.db,self.temp.name,1,{'lease':'lease','offset':0,'content':base64.b64encode(body).decode()})
                with self.assertRaises(ValueError): export_transfer.finish(self.db,self.temp.name,1,{'lease':'lease'})
                self.assertFalse(export_transfer.paths(self.temp.name,1)[1].exists())
                export_transfer.paths(self.temp.name,1)[0].unlink();self.db.execute('DELETE FROM model_exports WHERE task_id=1');self.db.commit()

    def test_lease_cancellation_hash_and_cleanup(self):
        with self.assertRaises(ValueError): export_transfer.begin(self.db,self.temp.name,1,{'lease':'wrong','size':4,'sha256':'0'*64})
        export_transfer.begin(self.db,self.temp.name,1,{'lease':'lease','size':4,'sha256':'0'*64});self.db.commit()
        export_transfer.chunk(self.db,self.temp.name,1,{'lease':'lease','offset':0,'content':base64.b64encode(b'data').decode()})
        with self.assertRaisesRegex(ValueError,'integrity'): export_transfer.finish(self.db,self.temp.name,1,{'lease':'lease'})
        self.db.execute("UPDATE worker_tasks SET state='cancelling' WHERE id=1");self.db.commit()
        with self.assertRaises(ValueError): export_transfer.chunk(self.db,self.temp.name,1,{'lease':'lease','offset':0,'content':base64.b64encode(b'data').decode()})
        storage_cleanup.install(self.db);self.db.execute('INSERT INTO export_cleanup_queue(task_id) VALUES (1)');storage_cleanup.clean_web(self.db,self.temp.name)
        self.assertFalse(export_transfer.paths(self.temp.name,1)[0].exists())
    def test_worker_capability_and_verified_completion(self):
        self.db.execute('DELETE FROM worker_tasks WHERE id=1');self.db.execute("INSERT INTO worker_tasks(id,kind,payload) VALUES (2,'model_export','{}')");self.db.commit()
        self.assertIsNone(tasks.claim(self.db,[]));self.db.commit()
        task=tasks.claim(self.db,['merged_export_v1']);self.db.commit();self.assertEqual(task['id'],2)
        with self.assertRaisesRegex(ValueError,'verified'): tasks.update(self.db,2,task['lease'],'completed',{})


class MergeExportTest(unittest.TestCase):
    def test_cpu_merge_uses_pinned_revision_and_writes_manifest(self):
        spec=importlib.util.spec_from_file_location('merge_export',Path(__file__).resolve().parents[2]/'worker/nvidia/merge_export.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        seen={}
        class Config:
            @staticmethod
            def from_pretrained(model,**kwargs): seen['config']=(model,kwargs);return SimpleNamespace(quantization_config=None)
        class Model:
            @staticmethod
            def from_pretrained(model,**kwargs): seen['model']=(model,kwargs);return object()
        class Tokenizer:
            @staticmethod
            def from_pretrained(model,**kwargs):
                seen['tokenizer']=(model,kwargs)
                return SimpleNamespace(save_pretrained=lambda output:(output/'tokenizer.json').write_text('{}'))
        class Adapter:
            @staticmethod
            def from_pretrained(path): return SimpleNamespace(peft_type='LORA',base_model_name_or_path='example/model')
        class Peft:
            @staticmethod
            def from_pretrained(model,path,**kwargs):
                def save(output,**settings): seen['save']=settings;(output/'model.safetensors').write_bytes(b'weights')
                return SimpleNamespace(merge_and_unload=lambda **kwargs:SimpleNamespace(save_pretrained=save))
        class Api:
            def model_info(self,model,**kwargs): seen['hub']=(model,kwargs);return SimpleNamespace(siblings=[SimpleNamespace(size=100,rfilename='model.safetensors')])
        modules={'huggingface_hub':SimpleNamespace(HfApi=Api),'transformers':SimpleNamespace(AutoConfig=Config,AutoModelForCausalLM=Model,AutoTokenizer=Tokenizer,__version__='test'),'peft':SimpleNamespace(PeftConfig=Adapter,PeftModel=Peft,__version__='test'),'torch':SimpleNamespace(__version__='test')}
        with tempfile.TemporaryDirectory() as directory,patch.dict(sys.modules,modules),patch.object(module,'available_memory',return_value=10**12):
            root=Path(directory);(root/'adapter').mkdir();job=root/'job.json';result=root/'result.json';job.write_text(json.dumps({'payload':{'model':'example/model','revision':'a'*40,'adapter_path':str(root/'adapter'),'adapter_run_id':3,'adapter_attempt_id':4,'max_bytes':10**9}}))
            module.main(job,result);metadata=json.loads(result.read_text())
            self.assertEqual(seen['model'][1]['revision'],'a'*40);self.assertEqual(seen['model'][1]['device_map'],{'':'cpu'});self.assertFalse(seen['model'][1]['trust_remote_code']);self.assertTrue(seen['save']['safe_serialization'])
            self.assertEqual(metadata['manifest']['adapter_attempt_id'],4);self.assertTrue((root/'merged.zip').is_file())

if __name__=='__main__': unittest.main()

class WorkerTransferIntegrationTest(unittest.TestCase):
    def test_worker_uploads_archive_over_outbound_http(self):
        import os
        import threading
        from http.server import ThreadingHTTPServer
        from llmtron.app import handler_for
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,{'LLM_TRON_WORKER_TOKEN':'worker','LLM_TRON_TRAINING_ENABLED':'1'}):
            root=Path(directory);path=root/'db.sqlite3';payload={'model':'example/model','revision':'a'*40,'adapter_run_id':3,'adapter_attempt_id':4}
            with database(path) as conn:
                jobs.install(conn);tasks.install(conn);conn.execute("INSERT INTO worker_tasks(id,kind,payload,state,lease_hash) VALUES (1,'model_export',?,'running',?)",(json.dumps(payload),digest('lease')))
            server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(path));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                with patch.dict(os.environ,{'LLM_TRON_URL':f'http://127.0.0.1:{server.server_port}'}):
                    spec=importlib.util.spec_from_file_location('export_worker_runner',Path(__file__).resolve().parents[2]/'worker/nvidia/runner.py');runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner);runner.TOKEN='worker'
                task_dir=root/'task';task_dir.mkdir();archive=task_dir/'merged.zip'
                manifest={'format':'huggingface-transformers-safetensors','base_model':'example/model','base_revision':'a'*40,'adapter_run_id':3,'adapter_attempt_id':4}
                with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_STORED) as bundle:
                    bundle.writestr('config.json','{}');bundle.writestr('tokenizer.json','{}');bundle.writestr('model.safetensors','weights');bundle.writestr('llm-tron-manifest.json',json.dumps(manifest))
                result=runner.upload_export({'id':1,'lease':'lease'},task_dir,{'archive':str(archive),'manifest':manifest})
                self.assertEqual(result['sha256'],hashlib.sha256(archive.read_bytes()).hexdigest());self.assertEqual((root/'exports'/'1.zip').read_bytes(),archive.read_bytes())
                with database(path) as conn:self.assertEqual(tasks.update(conn,1,'lease','completed',result),'completed')
            finally: server.shutdown();server.server_close();thread.join(timeout=5)
