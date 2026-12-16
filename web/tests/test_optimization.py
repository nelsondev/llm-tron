import json
import tempfile
import unittest
from pathlib import Path
from llmtron import jobs, optimization
from llmtron.store import database, canonical


class OptimizationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.context = database(Path(self.temp.name) / 'test.sqlite')
        self.db = self.context.__enter__(); db = self.db
        jobs.install(db); optimization.install(db)
        db.execute("INSERT INTO projects(id,name,description,task_type) VALUES (1,'p','','text')")
        db.execute("INSERT INTO versions(id,project_id,name,seed,sha256) VALUES (1,1,'v','1','hash')")
        for i, split in enumerate(('train','valid'),1):
            db.execute('INSERT INTO version_examples(version_id,example_id,split,snapshot) VALUES (1,?,?,?)', (i,split,canonical({'input':'x','output':'y'})))
        config={'model_revision':'abc','settings_version':2,'worker_capability':'advanced_training_v1','learning_rate':.0001,'lora_rank':8,'checkpoint_policy':'best_latest'}
        db.execute("INSERT INTO runs(id,project_id,version_id,name,base_model,config,status) VALUES (1,1,1,'source','model',?,'draft')", (canonical(config),))
        self.data={'trial_limit':2,'space':{'learning_rate':[.00001,.0005],'lora_rank':[4,16]}}

    def tearDown(self):
        self.context.__exit__(None,None,None); self.temp.cleanup()

    def test_sequential_trials_use_validation_and_cancel(self):
        db=self.db; sid=optimization.create(db,1,1,'study',self.data)
        optimization.start(db,1,sid); optimization.schedule(db)
        first=optimization.details(db,1,sid)['trials'][0]
        self.assertEqual(first['status'],'queued')
        optimization.schedule(db); self.assertEqual(len(optimization.details(db,1,sid)['trials']),1)
        db.execute("UPDATE runs SET status='completed' WHERE id=?", (first['id'],))
        attempt=db.execute("INSERT INTO job_attempts(run_id,lease_hash,state) VALUES (?,'h','completed')",(first['id'],)).lastrowid
        for loss in (1.1,0.8,0.9): db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(attempt,json.dumps({'validation_loss':loss})))
        optimization.schedule(db); group=optimization.details(db,1,sid)
        self.assertEqual(group['trials'][0]['validation_loss'],.8)
        self.assertEqual(len(group['trials']),2)
        self.assertEqual(group['trials'][1]['status'],'queued')
        optimization.cancel(db,1,sid)
        group=optimization.details(db,1,sid)
        self.assertEqual(group['study']['state'],'cancelled'); self.assertEqual(group['trials'][1]['status'],'cancelled')
        optimization.schedule(db); self.assertEqual(len(optimization.details(db,1,sid)['trials']),2)

    def test_optuna_suggests_integer_step_budgets(self):
        db=self.db
        data={'trial_limit':2,'space':{'steps':[50,75]}}
        sid=optimization.create(db,1,1,'step study',data)
        optimization.start(db,1,sid); optimization.schedule(db)
        trial=optimization.details(db,1,sid)['trials'][0]
        self.assertIsInstance(trial['params']['steps'],int)
        self.assertGreaterEqual(trial['params']['steps'],50)
        self.assertLessEqual(trial['params']['steps'],75)
        self.assertEqual(trial['config']['steps'],trial['params']['steps'])
        config=json.loads(db.execute('SELECT config FROM runs WHERE id=1').fetchone()[0]);config['budget_mode']='epochs'
        db.execute('UPDATE runs SET config=? WHERE id=1',(canonical(config),))
        with self.assertRaisesRegex(ValueError,'step-based'):
            optimization.create(db,1,1,'invalid epoch study',data)
        with self.assertRaises(ValueError):
            optimization.create(db,1,1,'bad range',{'trial_limit':2,'space':{'steps':[1.5,100]}})

    def test_rejects_bad_search_ranges_and_missing_validation(self):
        for data in ({'trial_limit':0,'space':self.data['space']},{'trial_limit':2,'space':{'learning_rate':[0,.1]}},{'trial_limit':2,'space':{'lora_rank':[4.5,16]}}):
            with self.assertRaises(ValueError): optimization.create(self.db,1,1,'study',data)
        self.db.execute("DELETE FROM version_examples WHERE split='valid'")
        with self.assertRaisesRegex(ValueError,'validation'): optimization.create(self.db,1,1,'study',self.data)
