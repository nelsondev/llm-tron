import json
import tempfile
import unittest
from pathlib import Path

from llmtron import jobs, tasks, optimization, storage_cleanup
from llmtron.store import database


class StorageCleanupTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        self.context=database(self.root/'db.sqlite'); self.db=self.context.__enter__(); db=self.db
        jobs.install(db); tasks.install(db); optimization.install(db)
        db.execute("INSERT INTO projects(id,name,description,task_type) VALUES (1,'p','','text')")
        db.execute("INSERT INTO versions(id,project_id,name,seed,sha256) VALUES (1,1,'v','1','hash')")
        db.execute("INSERT INTO runs(id,project_id,version_id,name,base_model,config,status) VALUES (1,1,1,'run','model','{}','completed')")
        db.execute("INSERT INTO job_attempts(id,run_id,lease_hash,state) VALUES (1,1,'h','completed')")
        db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (1,'log','log')")
        db.execute("INSERT INTO job_artifacts(attempt_id,name,sha256,size) VALUES (1,'manifest.json','hash',1)")
        artifact=self.root/'artifacts'/'1'/'manifest.json'; artifact.parent.mkdir(parents=True); artifact.write_text('x')
        db.commit()

    def tearDown(self):
        self.context.__exit__(None,None,None); self.temp.cleanup()

    def test_remove_run_persists_cleanup_and_never_reuses_ids(self):
        db=self.db
        db.execute("INSERT INTO worker_tasks(id,kind,payload,state,result) VALUES (1,'evaluation',?,'completed','{}')",(json.dumps({'adapter_attempt_id':1}),))
        storage_cleanup.remove_runs(db,[1]); db.commit()
        self.assertIsNone(db.execute('SELECT id FROM runs WHERE id=1').fetchone())
        self.assertEqual(db.execute('SELECT count(*) FROM job_events').fetchone()[0],0)
        self.assertEqual(db.execute('SELECT count(*) FROM job_artifacts').fetchone()[0],0)
        self.assertEqual(db.execute('SELECT count(*) FROM worker_tasks').fetchone()[0],0)
        self.assertEqual(db.execute('SELECT worker_done FROM run_cleanup_queue WHERE attempt_id=1').fetchone()[0],0)
        storage_cleanup.clean_web(db,self.root); db.commit()
        self.assertFalse((self.root/'artifacts'/'1').exists())
        self.assertEqual(db.execute('SELECT web_done FROM run_cleanup_queue WHERE attempt_id=1').fetchone()[0],1)
        self.assertGreater(jobs.next_run_id(db),1)
        self.assertGreaterEqual(db.execute('SELECT value FROM attempt_counter WHERE id=1').fetchone()[0],1)

    def test_prune_study_weights_keeps_best_history_and_finished_evaluations(self):
        db=self.db
        db.execute("UPDATE runs SET config=?,status='draft' WHERE id=1",(json.dumps({'model_revision':'a'*40,'settings_version':2}),))
        db.execute("INSERT INTO version_examples(version_id,example_id,split,snapshot) VALUES (1,1,'valid','{}')")
        sid=optimization.create(db,1,1,'study',{'trial_limit':3,'space':{'learning_rate':[.00001,.001]}})
        for number,loss in ((1,.4),(2,.8)):
            run_id=number+1
            db.execute("INSERT INTO runs(id,project_id,version_id,name,base_model,config,status) VALUES (?,1,1,?,'model','{}','completed')",(run_id,f'trial {number}'))
            db.execute("INSERT INTO optimization_trials(study_id,number,run_id,params) VALUES (?,?,?,'{}')",(sid,number,run_id))
            db.execute("INSERT INTO job_attempts(id,run_id,lease_hash,state) VALUES (?,?,'h','completed')",(run_id,run_id))
            db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(run_id,json.dumps({'event':'checkpoint','step':10,'validation_loss':loss})))
            for name in ('adapter/adapter_config.json','adapter/adapter_model.safetensors','checkpoint-10/adapter_config.json','manifest.json'):
                db.execute("INSERT INTO job_artifacts(attempt_id,name,sha256,size) VALUES (?,?, 'hash', 1)",(run_id,name))
                path=self.root/'artifacts'/str(run_id)/name; path.parent.mkdir(parents=True,exist_ok=True); path.write_text('x')
        db.execute("INSERT INTO worker_tasks(id,kind,payload,state,result) VALUES (1,'evaluation',?,'running','{}')",(json.dumps({'adapter_attempt_id':3}),))
        with self.assertRaisesRegex(ValueError,'evaluations'): optimization.prune_adapters(db,1,sid)
        self.assertEqual(db.execute('SELECT count(*) FROM adapter_cleanup_queue').fetchone()[0],0)
        db.execute("UPDATE worker_tasks SET state='completed' WHERE id=1")
        result=optimization.prune_adapters(db,1,sid); db.commit()
        self.assertEqual(result,{'kept_run_id':2,'removed_trials':1})
        storage_cleanup.clean_web(db,self.root); db.commit()
        self.assertTrue((self.root/'artifacts'/'2'/'adapter').exists())
        self.assertFalse((self.root/'artifacts'/'3'/'adapter').exists())
        self.assertFalse((self.root/'artifacts'/'3'/'checkpoint-10').exists())
        self.assertTrue((self.root/'artifacts'/'3'/'manifest.json').exists())
        self.assertEqual(db.execute('SELECT count(*) FROM optimization_trials WHERE study_id=?',(sid,)).fetchone()[0],2)
        self.assertEqual(db.execute('SELECT count(*) FROM worker_tasks WHERE id=1').fetchone()[0],1)
        self.assertIsNotNone(db.execute('SELECT attempt_id FROM adapter_cleanup_queue WHERE attempt_id=3').fetchone())

    def test_active_evaluation_prevents_deletion(self):
        db=self.db
        db.execute("INSERT INTO worker_tasks(kind,payload,state) VALUES ('evaluation',?,'running')",(json.dumps({'adapter_attempt_id':1}),))
        with self.assertRaisesRegex(ValueError,'evaluations'): storage_cleanup.remove_runs(db,[1])
        self.assertIsNotNone(db.execute('SELECT id FROM runs WHERE id=1').fetchone())
        self.assertTrue((self.root/'artifacts'/'1'/'manifest.json').exists())

    def test_failed_file_cleanup_is_retried(self):
        from unittest.mock import patch
        storage_cleanup.remove_runs(self.db,[1]); self.db.commit()
        with patch('llmtron.storage_cleanup.shutil.rmtree', side_effect=OSError('busy')):
            storage_cleanup.clean_web(self.db,self.root)
        self.assertEqual(self.db.execute('SELECT web_done FROM run_cleanup_queue WHERE attempt_id=1').fetchone()[0],0)
        storage_cleanup.clean_web(self.db,self.root)
        self.assertEqual(self.db.execute('SELECT web_done FROM run_cleanup_queue WHERE attempt_id=1').fetchone()[0],1)

    def test_active_attempt_events_are_not_compacted(self):
        db=self.db
        db.execute("UPDATE job_attempts SET state='running' WHERE id=1")
        for step in range(1,301):
            db.execute("INSERT INTO job_events(attempt_id,kind,message,created_at) VALUES (1,'log',?,datetime('now','-31 days'))",(json.dumps({'step':step,'loss':1.0}),))
        self.assertEqual(storage_cleanup.compact_old_steps(db),0)
        self.assertEqual(db.execute('SELECT count(*) FROM job_events').fetchone()[0],301)

    def test_compaction_keeps_checkpoints_recent_events_and_active_runs(self):
        db=self.db
        for step in range(1,501):
            db.execute("INSERT INTO job_events(attempt_id,kind,message,created_at) VALUES (1,'log',?,datetime('now','-31 days'))",(json.dumps({'step':step,'loss':1.0}),))
        db.execute("INSERT INTO job_events(attempt_id,kind,message,created_at) VALUES (1,'log',?,datetime('now','-31 days'))",(json.dumps({'event':'checkpoint','step':100,'validation_loss':0.5}),))
        removed=storage_cleanup.compact_old_steps(db)
        self.assertGreater(removed,0)
        events=[json.loads(r['message']) for r in db.execute("SELECT message FROM job_events WHERE json_valid(message)")]
        steps={e.get('step') for e in events if 'loss' in e}
        self.assertIn(20,steps); self.assertNotIn(21,steps); self.assertIn(499,steps)
        self.assertTrue(any(e.get('event')=='checkpoint' for e in events))
        self.assertEqual(storage_cleanup.compact_old_steps(db),0)


if __name__=='__main__': unittest.main()
