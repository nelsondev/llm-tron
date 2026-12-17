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

    def test_analysis_uses_recorded_checkpoints_and_actual_steps(self):
        db=self.db; sid=optimization.create(db,1,1,'analysis',self.data)
        config={'model_revision':'abc','settings_version':2,'steps':300,'checkpoint_policy':'best_latest'}
        rid=db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (1,1,'trial','model',?,'completed')",(canonical(config),)).lastrowid
        db.execute('INSERT INTO optimization_trials(study_id,number,run_id,params) VALUES (?,1,?,?)',(sid,rid,canonical({'learning_rate':.0001,'lora_rank':8})))
        aid=db.execute("INSERT INTO job_attempts(run_id,lease_hash,state) VALUES (?,'x','completed')",(rid,)).lastrowid
        for event in ({'event':'checkpoint','step':50,'validation_loss':2.0},{'event':'checkpoint','step':100,'validation_loss':1.0},{'event':'checkpoint','step':150,'validation_loss':1.5},{'status':'completed','completed_steps':160,'validation_loss':1.0}):
            db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(aid,canonical(event)))
        result=optimization.analysis(db,1,sid)['trials'][0]
        self.assertEqual((result['best_step'],result['best_loss'],result['planned_steps'],result['actual_steps']),(100,1.0,300,160))
        self.assertEqual([p['step'] for p in result['checkpoints']],[50,100,150])
        self.assertIsNone(optimization.analysis(db,1,sid,importance=True)['importance'])
        with self.assertRaises(LookupError): optimization.analysis(db,2,sid)

    def test_importance_uses_only_completed_trials(self):
        db=self.db; sid=optimization.create(db,1,1,'importance',self.data)
        for i in range(12):
            config={'model_revision':'abc','settings_version':2,'steps':100,'checkpoint_policy':'best_latest'}
            rid=db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (1,1,?,'model',?,'completed')",(f'trial {i}',canonical(config))).lastrowid
            db.execute('INSERT INTO optimization_trials(study_id,number,run_id,params) VALUES (?,?,?,?)',(sid,i+1,rid,canonical({'learning_rate':.00001+i*.00002,'lora_rank':4+i})))
            aid=db.execute("INSERT INTO job_attempts(run_id,lease_hash,state) VALUES (?,'x','completed')",(rid,)).lastrowid
            db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(aid,canonical({'event':'checkpoint','step':50,'validation_loss':1+i/10})))
        result=optimization.analysis(db,1,sid,importance=True)
        self.assertEqual(result['count'],12)
        self.assertEqual(set(result['importance']),{'learning_rate','lora_rank'})
        self.assertAlmostEqual(sum(result['importance'].values()),1)

    def test_pause_study_holds_queued_trial_and_resumes(self):
        db=self.db
        sid=optimization.create(db,1,1,'pause',self.data)
        optimization.start(db,1,sid)
        optimization.schedule(db)
        trial=optimization.details(db,1,sid)['trials'][0]
        optimization.set_pause(db,1,sid,True)
        self.assertEqual(optimization.details(db,1,sid)['study']['state'],'paused')
        self.assertEqual(db.execute('SELECT pause_requested FROM runs WHERE id=?',(trial['id'],)).fetchone()[0],1)
        db.commit()
        self.assertIsNone(jobs.claim_next(db,['advanced_training_v1']))
        db.commit()
        optimization.set_pause(db,1,sid,False)
        db.commit()
        self.assertIsNotNone(jobs.claim_next(db,['advanced_training_v1']))

    def test_global_queue_hold_blocks_both_kinds_of_claim(self):
        from llmtron import tasks
        db=self.db
        tasks.install(db)
        jobs.queue_run(db,1,1)
        db.execute("INSERT INTO worker_tasks(kind,payload) VALUES ('model_check','{}')")
        jobs.set_queue_paused(db,True)
        db.commit()
        self.assertIsNone(jobs.claim_next(db,['advanced_training_v1']))
        db.commit()
        self.assertIsNone(tasks.claim(db))
        db.commit()
        jobs.set_queue_paused(db,False)
        db.commit()
        self.assertIsNotNone(tasks.claim(db))

    def test_live_pause_requires_capable_worker(self):
        db=self.db
        jobs.queue_run(db,1,1); db.commit()
        job=jobs.claim_next(db,['advanced_training_v1']); db.commit()
        jobs.update_attempt(db,job['attempt_id'],job['lease'],'running')
        with self.assertRaisesRegex(jobs.JobConflict,'worker must be updated'):
            jobs.set_pause(db,1,1,True)
        db.execute("INSERT OR REPLACE INTO worker_status(id,name,details,last_seen) VALUES (1,'test',?,CURRENT_TIMESTAMP)",(canonical({'capabilities':['pause_training_v1']}),))
        jobs.set_pause(db,1,1,True)
        self.assertEqual(db.execute('SELECT pause_requested FROM runs WHERE id=1').fetchone()[0],1)
        jobs.set_pause(db,1,1,False)
        self.assertEqual(db.execute('SELECT pause_requested FROM runs WHERE id=1').fetchone()[0],0)

    def test_sampler_persists_and_defaults_to_tpe(self):
        db=self.db
        default=optimization.create(db,1,1,'default',self.data)
        gaussian=optimization.create(db,1,1,'gp',{**self.data,'sampler':'gaussian'})
        self.assertEqual(optimization.details(db,1,default)['study']['sampler'],'tpe')
        self.assertEqual(optimization.details(db,1,gaussian)['study']['sampler'],'gaussian')
        with self.assertRaisesRegex(ValueError,'TPE or Gaussian'):
            optimization.create(db,1,1,'bad',{**self.data,'sampler':'unknown'})

    def test_exploration_probability_and_l1_search_are_saved_and_validated(self):
        from unittest.mock import patch
        import optuna
        db=self.db
        data={'trial_limit':2,'space':{'l1_regularization':[0,.0001]},'sampler':'tpe','exploration_rate':.25}
        sid=optimization.create(db,1,1,'explore',data)
        self.assertEqual(optimization.details(db,1,sid)['study']['exploration_rate'],.25)
        with self.assertRaisesRegex(ValueError,'Exploration'):
            optimization.create(db,1,1,'bad',{**data,'exploration_rate':1.01})
        with patch('optuna.samplers.RandomSampler',wraps=optuna.samplers.RandomSampler) as random_sampler:
            params=optimization.sample_parameters('tpe',data['space'],[],42,1)
            self.assertTrue(random_sampler.called)
        self.assertTrue(0<=params['l1_regularization']<=.0001)

    def test_gaussian_sampling_does_not_hold_database_write_lock(self):
        import threading
        from unittest.mock import patch
        gate=threading.Event(); entered=threading.Event(); db=self.db
        sid=optimization.create(db,1,1,'gp',{**self.data,'sampler':'gaussian'})
        optimization.start(db,1,sid); db.commit()
        def sample(*args):
            entered.set(); gate.wait(timeout=5)
            return {'learning_rate':0.0001,'lora_rank':8}
        try:
            with patch.object(optimization,'sample_parameters',side_effect=sample):
                optimization.schedule(db); db.commit()
                self.assertTrue(entered.wait(2))
                self.assertEqual(optimization.details(db,1,sid)['trials'],[])
                with database(Path(self.temp.name)/'test.sqlite') as other:
                    other.execute("UPDATE projects SET description='not blocked' WHERE id=1")
                gate.set()
                key=(str(Path(self.temp.name)/'test.sqlite'),sid)
                optimization._gp_pending[key][1].result(timeout=5)
                optimization.schedule(db)
                self.assertEqual(len(optimization.details(db,1,sid)['trials']),1)
        finally:
            gate.set()

    def test_cancelled_study_does_not_enqueue_finished_background_suggestion(self):
        import threading
        from unittest.mock import patch
        gate=threading.Event(); entered=threading.Event(); db=self.db
        sid=optimization.create(db,1,1,'cancel gp',{**self.data,'sampler':'gaussian'})
        optimization.start(db,1,sid); db.commit()
        def sample(*args):
            entered.set(); gate.wait(timeout=5)
            return {'learning_rate':0.0001,'lora_rank':8}
        try:
            with patch.object(optimization,'sample_parameters',side_effect=sample):
                optimization.schedule(db); db.commit(); self.assertTrue(entered.wait(2))
                key=(str(Path(self.temp.name)/'test.sqlite'),sid)
                future=optimization._gp_pending[key][1]
                optimization.cancel(db,1,sid); db.commit(); gate.set(); future.result(timeout=5)
                optimization.schedule(db)
                self.assertEqual(optimization.details(db,1,sid)['trials'],[])
                self.assertNotIn(key,optimization._gp_pending)
        finally:
            gate.set()

    def test_gaussian_sampler_uses_real_completed_observations(self):
        import importlib.util
        if not importlib.util.find_spec('torch') or not importlib.util.find_spec('scipy'):
            self.skipTest('Gaussian sampler dependencies are not installed')
        space={'steps':[20,120],'learning_rate':[.00001,.0005]}
        observations=[{'params':{'steps':step,'learning_rate':rate},'value':loss} for step,rate,loss in
                      ((30,.00002,3.5),(40,.00004,3.0),(60,.0001,2.8),(80,.0002,2.9),(100,.0004,3.3))]
        params=optimization.sample_parameters('gaussian',space,observations,42)
        self.assertTrue(20<=params['steps']<=120)
        self.assertTrue(.00001<=params['learning_rate']<=.0005)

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
        self.assertEqual(group['trials'][0]['validation_event_id'],db.execute('SELECT MAX(id) FROM job_events WHERE attempt_id=?',(attempt,)).fetchone()[0])
        self.assertIsNotNone(group['trials'][0]['validation_recorded_at'])
        self.assertIsNone(group['trials'][1]['validation_event_id'])
        self.assertEqual(optimization.score_info(db,first['id'],{'checkpoint_policy':'all'})['loss'],.9)
        self.assertEqual(len(group['trials']),2)
        self.assertEqual(group['trials'][1]['status'],'queued')
        optimization.cancel(db,1,sid)
        group=optimization.details(db,1,sid)
        self.assertEqual(group['study']['state'],'cancelled'); self.assertEqual(group['trials'][1]['status'],'cancelled')
        optimization.schedule(db); self.assertEqual(len(optimization.details(db,1,sid)['trials']),2)

    def test_study_time_budget_stops_new_trials_without_cancelling_active(self):
        db=self.db
        data={**self.data,'time_limit_seconds':300}
        sid=optimization.create(db,1,1,'timed',data);optimization.start(db,1,sid)
        optimization.schedule(db);trial=optimization.details(db,1,sid)['trials'][0]
        db.execute("UPDATE optimization_studies SET started_at=datetime('now','-10 minutes') WHERE id=?",(sid,))
        optimization.schedule(db)
        group=optimization.details(db,1,sid)
        self.assertEqual(group['study']['state'],'running');self.assertEqual(len(group['trials']),1)
        db.execute("UPDATE runs SET status='completed' WHERE id=?",(trial['id'],))
        optimization.schedule(db);group=optimization.details(db,1,sid)
        self.assertEqual(group['study']['state'],'completed');self.assertEqual(group['study']['completion_reason'],'time_budget')
        self.assertEqual(len(group['trials']),1)
        with self.assertRaises(ValueError): optimization.create(db,1,1,'short',{**data,'time_limit_seconds':1})

    def test_prunes_only_after_comparable_completed_trials(self):
        db=self.db
        config=json.loads(db.execute('SELECT config FROM runs WHERE id=1').fetchone()[0]);config['steps']=200
        db.execute('UPDATE runs SET config=? WHERE id=1',(canonical(config),))
        sid=optimization.create(db,1,1,'pruning',{'trial_limit':5,'space':{'steps':[150,200]}})
        optimization.start(db,1,sid)
        for index in range(4):
            optimization.schedule(db)
            trial=optimization.details(db,1,sid)['trials'][-1]; run_id=trial['id']
            state='completed' if index<3 else 'running'
            db.execute('UPDATE runs SET status=? WHERE id=?',(state,run_id))
            attempt=db.execute('INSERT INTO job_attempts(run_id,lease_hash,state) VALUES (?,?,?)',(run_id,'hash',state)).lastrowid
            event={'event':'checkpoint','step':60,'validation_loss':1.0 if index<3 else 2.0}
            db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(attempt,json.dumps(event)))
        optimization.maybe_prune(db,attempt,[{'message':json.dumps(event)}])
        group=optimization.details(db,1,sid); last=group['trials'][-1]
        self.assertEqual(last['pruned_at_step'],60); self.assertEqual(last['display_status'],'pruning')
        self.assertEqual(last['validation_loss'],2.0)
        self.assertIsNotNone(last['validation_event_id'])
        self.assertEqual(db.execute('SELECT state FROM job_attempts WHERE id=?',(attempt,)).fetchone()[0],'cancelling')
        optimization.maybe_prune(db,attempt,[{'message':json.dumps(event)}])
        self.assertEqual(db.execute("SELECT count(*) FROM job_events WHERE attempt_id=? AND kind='state'",(attempt,)).fetchone()[0],1)

    def test_pruned_result_reports_last_checkpoint_without_becoming_completed(self):
        import optuna
        from unittest.mock import patch
        db=self.db; sid=optimization.create(db,1,1,'study',self.data)
        optimization.start(db,1,sid); optimization.schedule(db)
        trial=optimization.details(db,1,sid)['trials'][0]
        db.execute("UPDATE runs SET status='cancelled' WHERE id=?",(trial['id'],))
        db.execute('UPDATE optimization_trials SET pruned_at_step=10 WHERE run_id=?',(trial['id'],))
        attempt=db.execute("INSERT INTO job_attempts(run_id,lease_hash,state) VALUES (?,'h','cancelled')",(trial['id'],)).lastrowid
        for step,loss in ((5,1.0),(10,2.0),(15,0.1)):
            db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(attempt,json.dumps({'event':'checkpoint','step':step,'validation_loss':loss})))
        result=optimization.details(db,1,sid)['trials'][0]
        self.assertEqual(result['display_status'],'pruned')
        self.assertEqual(result['validation_loss'],2.0)
        original=optuna.create_study
        created=[]
        def capture_study(*args, **kwargs):
            study=original(*args, **kwargs); created.append(study); return study
        with patch('optuna.create_study', side_effect=capture_study):
            optimization.schedule(db)
        pruned=[t for t in created[0].trials if t.state == optuna.trial.TrialState.PRUNED]
        self.assertEqual(len(pruned),1)
        self.assertEqual(pruned[0].intermediate_values,{5:1.0,10:2.0})
        self.assertEqual(len(optimization.details(db,1,sid)['trials']),2)

    def test_short_trials_are_pruned_only_after_two_comparable_checkpoints(self):
        db=self.db
        config=json.loads(db.execute('SELECT config FROM runs WHERE id=1').fetchone()[0])
        config.update(steps=20, eval_interval=5)
        db.execute('UPDATE runs SET config=? WHERE id=1',(canonical(config),))
        sid=optimization.create(db,1,1,'short',{'trial_limit':5,'space':{'steps':[16,20]}})
        optimization.start(db,1,sid)
        for index in range(4):
            optimization.schedule(db)
            trial=optimization.details(db,1,sid)['trials'][-1]; run_id=trial['id']
            state='completed' if index<3 else 'running'
            db.execute('UPDATE runs SET status=? WHERE id=?',(state,run_id))
            attempt=db.execute('INSERT INTO job_attempts(run_id,lease_hash,state) VALUES (?,?,?)',(run_id,'hash',state)).lastrowid
            event={'event':'checkpoint','step':5,'validation_loss':1.0 if index<3 else 2.0}
            db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(attempt,json.dumps(event)))
            if index<3:
                event={'event':'checkpoint','step':10,'validation_loss':1.0}
                db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(attempt,json.dumps(event)))
        optimization.maybe_prune(db,attempt,[{'message':json.dumps(event)}])
        self.assertEqual(db.execute('SELECT state FROM job_attempts WHERE id=?',(attempt,)).fetchone()[0], 'running')
        event={'event':'checkpoint','step':10,'validation_loss':2.0}
        db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(attempt,json.dumps(event)))
        optimization.maybe_prune(db,attempt,[{'message':json.dumps(event)}])
        self.assertEqual(db.execute('SELECT state FROM job_attempts WHERE id=?',(attempt,)).fetchone()[0], 'cancelling')

    def test_long_trial_waits_for_its_own_relative_warmup(self):
        db=self.db
        config=json.loads(db.execute('SELECT config FROM runs WHERE id=1').fetchone()[0])
        config.update(steps=400, eval_interval=20)
        db.execute('UPDATE runs SET config=? WHERE id=1',(canonical(config),))
        sid=optimization.create(db,1,1,'long',{'trial_limit':5,'space':{'steps':[300,400]}})
        optimization.start(db,1,sid)
        for index in range(4):
            optimization.schedule(db)
            trial=optimization.details(db,1,sid)['trials'][-1]; run_id=trial['id']
            state='completed' if index<3 else 'running'
            db.execute('UPDATE runs SET status=? WHERE id=?',(state,run_id))
            attempt=db.execute('INSERT INTO job_attempts(run_id,lease_hash,state) VALUES (?,?,?)',(run_id,'hash',state)).lastrowid
            for step in (20,60) if index==3 else (20,60,100):
                event={'event':'checkpoint','step':step,'validation_loss':1.0 if index<3 else 2.0}
                db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(attempt,json.dumps(event)))
        optimization.maybe_prune(db,attempt,[{'message':json.dumps(event)}])
        self.assertEqual(db.execute('SELECT state FROM job_attempts WHERE id=?',(attempt,)).fetchone()[0], 'running')
        event={'event':'checkpoint','step':100,'validation_loss':2.0}
        db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'log',?)",(attempt,json.dumps(event)))
        optimization.maybe_prune(db,attempt,[{'message':json.dumps(event)}])
        self.assertEqual(db.execute('SELECT state FROM job_attempts WHERE id=?',(attempt,)).fetchone()[0], 'cancelling')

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
