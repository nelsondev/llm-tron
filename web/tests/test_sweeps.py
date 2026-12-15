import json
import tempfile
import unittest
from pathlib import Path
from llmtron.store import database, create_version
from llmtron import sweeps

class SweepTest(unittest.TestCase):
    def test_grid_queue_and_comparison(self):
        with tempfile.TemporaryDirectory() as tmp, database(Path(tmp)/'db') as db:
            pid=db.execute("INSERT INTO projects(name,description,task_type) VALUES ('p','','text')").lastrowid
            for i in range(10): db.execute("INSERT INTO examples(project_id,input,output,label_origin,review_state) VALUES (?,?,?,'unknown','unreviewed')",(pid,str(i),str(i)))
            vid=create_version(db,pid,{'name':'v'})
            rid=db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,?,?,'HuggingFaceTB/SmolLM2-135M-Instruct',?,'draft')",(pid,vid,'template',json.dumps({'system_prompt':'p','model_revision':'12fd25f77366fa6b3b4b768ec3050bf629380bac'}))).lastrowid
            sid=sweeps.create(db,pid,{'name':'search','source_run_id':rid,'grid':{'steps':[10,20],'learning_rate':[0.0001,0.0002],'lora_rank':[8],'max_seq_length':[2048],'seed':[42]}})
            rows=sweeps.details(db,pid,sid)['runs']; self.assertEqual(len(rows),4)
            self.assertEqual({r['config']['system_prompt'] for r in rows},{'p'})
            sweeps.queue(db,pid,sid)
            self.assertTrue(all(r['status']=='queued' for r in sweeps.details(db,pid,sid)['runs']))
            sweeps.cancel(db,pid,sid)
            self.assertTrue(all(r['status']=='cancelled' for r in sweeps.details(db,pid,sid)['runs']))
            with self.assertRaises(ValueError): sweeps.create(db,pid,{'name':'bad','source_run_id':rid,'grid':{'steps':list(range(1,98))}})
