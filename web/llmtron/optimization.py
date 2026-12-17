"""Sequential Optuna studies using the existing transactional training queue."""
import json
import logging
import math
import random
import threading
from concurrent.futures import ThreadPoolExecutor
from . import jobs
from .store import canonical

_gp_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='optuna-gp')
_gp_pending = {}
_gp_lock = threading.Lock()


def install(db):
    db.execute('''CREATE TABLE IF NOT EXISTS optimization_studies (
        id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
        source_run_id INTEGER NOT NULL REFERENCES runs(id), name TEXT NOT NULL,
        search_space TEXT NOT NULL, trial_limit INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'draft',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, deleted_at TEXT)''')
    db.execute('''CREATE TABLE IF NOT EXISTS optimization_trials (
        study_id INTEGER NOT NULL REFERENCES optimization_studies(id), number INTEGER NOT NULL,
        run_id INTEGER NOT NULL UNIQUE REFERENCES runs(id), params TEXT NOT NULL,
        PRIMARY KEY(study_id,number))''')
    db.execute('CREATE INDEX IF NOT EXISTS optimization_studies_project_order ON optimization_studies(project_id,id DESC)')
    if 'pruned_at_step' not in {r['name'] for r in db.execute('PRAGMA table_info(optimization_trials)')}:
        db.execute('ALTER TABLE optimization_trials ADD COLUMN pruned_at_step INTEGER')
    columns={r['name'] for r in db.execute('PRAGMA table_info(optimization_studies)')}
    if 'sampler' not in columns: db.execute("ALTER TABLE optimization_studies ADD COLUMN sampler TEXT NOT NULL DEFAULT 'tpe'")
    if 'exploration_rate' not in columns: db.execute("ALTER TABLE optimization_studies ADD COLUMN exploration_rate REAL NOT NULL DEFAULT 0")
    if 'time_limit_seconds' not in columns: db.execute('ALTER TABLE optimization_studies ADD COLUMN time_limit_seconds INTEGER')
    if 'started_at' not in columns: db.execute('ALTER TABLE optimization_studies ADD COLUMN started_at TEXT')
    if 'paused_at' not in columns: db.execute('ALTER TABLE optimization_studies ADD COLUMN paused_at TEXT')
    if 'completion_reason' not in columns: db.execute('ALTER TABLE optimization_studies ADD COLUMN completion_reason TEXT')


def create(db, project_id, source_id, name, data):
    install(db)
    source = db.execute('SELECT * FROM runs WHERE id=? AND project_id=? AND deleted_at IS NULL', (source_id, project_id)).fetchone()
    if not source or not json.loads(source['config']).get('model_revision'):
        raise ValueError('Choose a run with a pinned model revision')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise ValueError('Study name must be between 1 and 80 characters')
    if not isinstance(data, dict):
        raise ValueError('Provide optimization settings')
    limit, space = data.get('trial_limit'), data.get('space')
    time_limit=data.get('time_limit_seconds')
    sampler=data.get('sampler','tpe')
    exploration=data.get('exploration_rate',0)
    if type(exploration) not in (int,float) or not math.isfinite(exploration) or not 0 <= exploration <= 1:
        raise ValueError('Exploration must be between 0% and 100%')
    if sampler not in ('tpe','gaussian'): raise ValueError('Choose TPE or Gaussian process sampling')
    if time_limit is not None and (type(time_limit) is not int or not 300 <= time_limit <= 604800):
        raise ValueError('Time budget must be between 5 minutes and 7 days')
    if type(limit) is not int or not 2 <= limit <= 96:
        raise ValueError('Choose between 2 and 96 trials')
    if not isinstance(space, dict) or not space or set(space) - {'steps', 'learning_rate', 'lora_rank', 'lora_dropout', 'weight_decay', 'l1_regularization', 'l2_regularization'}:
        raise ValueError('Choose at least one supported optimization parameter')
    bounds = {'steps': (1, 10000), 'learning_rate': (0.000001, 0.001), 'lora_rank': (1, 64), 'lora_dropout': (0, .5), 'weight_decay': (0, 1), 'l1_regularization': (0, .1), 'l2_regularization': (0, .1)}
    normalized = {}
    for key, values in space.items():
        if not isinstance(values, list) or len(values) != 2 or any(type(x) not in (int, float) or not math.isfinite(x) for x in values):
            raise ValueError(f'Invalid range for {key}')
        low, high = values
        if low < bounds[key][0] or high > bounds[key][1] or low >= high or (key in ('steps', 'lora_rank') and any(type(x) is not int for x in values)):
            raise ValueError(f'Invalid range for {key}')
        normalized[key] = [low, high]
    if 'steps' in normalized and json.loads(source['config']).get('budget_mode') == 'epochs':
        raise ValueError('Choose step-based training to optimize training steps')
    if json.loads(source['config']).get('settings_version') != 2:
        raise ValueError('Optimization requires the new training settings')
    if not db.execute("SELECT 1 FROM version_examples WHERE version_id=? AND split='valid'", (source['version_id'],)).fetchone():
        raise ValueError('Optimization requires validation examples')
    return db.execute('INSERT INTO optimization_studies(project_id,source_run_id,name,search_space,trial_limit,time_limit_seconds,sampler,exploration_rate) VALUES (?,?,?,?,?,?,?,?)', (project_id, source_id, name.strip(), canonical(normalized), limit,time_limit,sampler,exploration)).lastrowid


def details(db, project_id, study_id):
    install(db)
    study = db.execute('SELECT * FROM optimization_studies WHERE id=? AND project_id=? AND deleted_at IS NULL', (study_id, project_id)).fetchone()
    if not study:
        raise LookupError('Optimization study not found')
    value = dict(study); value['search_space'] = json.loads(value['search_space'])
    trials = []
    for row in db.execute('SELECT t.number,t.params,t.pruned_at_step,r.* FROM optimization_trials t JOIN runs r ON r.id=t.run_id WHERE t.study_id=? ORDER BY t.number', (study_id,)):
        trial = dict(row); trial['params'] = json.loads(trial['params']); trial['config'] = json.loads(trial['config'])
        if trial['pruned_at_step'] is not None and trial['status'] in ('cancelled', 'cancelling'):
            trial['display_status'] = 'pruned' if trial['status'] == 'cancelled' else 'pruning'
        else:
            trial['display_status'] = trial['status']
        result = (score_info(db, trial['id'], trial['config']) if trial['status'] == 'completed' else
                  pruned_score_info(db, trial['id'], trial['pruned_at_step']) if trial['display_status'] in ('pruned', 'pruning') else None)
        trial['validation_loss'] = result['loss'] if result else None
        trial['validation_event_id'] = result['event_id'] if result else None
        trial['validation_recorded_at'] = result['recorded_at'] if result else None
        attempt=db.execute('SELECT id FROM job_attempts WHERE run_id=? ORDER BY id DESC LIMIT 1',(trial['id'],)).fetchone()
        trial['adapter_available']=bool(attempt and all(db.execute('SELECT 1 FROM job_artifacts WHERE attempt_id=? AND name=?',(attempt['id'],'adapter/'+name)).fetchone() for name in ('adapter_config.json','adapter_model.safetensors')))
        trial['has_weights']=bool(attempt and db.execute("SELECT 1 FROM job_artifacts WHERE attempt_id=? AND (name LIKE 'adapter/%' OR name LIKE 'checkpoint-%/%') LIMIT 1",(attempt['id'],)).fetchone())
        trials.append(trial)
    return {'study': value, 'trials': trials}


def analysis(db, project_id, study_id, importance=False):
    """Fetch measured checkpoints on demand; never infer missing historical values."""
    group=details(db,project_id,study_id)
    if importance:
        space=group['study']['search_space']
        complete=[t for t in group['trials'] if t['status']=='completed' and type(t['validation_loss']) in (int,float) and all(k in t['params'] for k in space)]
        if len(complete)<10:
            return {'count':len(complete),'importance':None,'message':'At least 10 completed, scored trials with the same search parameters are needed.'}
        import optuna
        distributions={k:(optuna.distributions.IntDistribution(*v) if k in ('steps','lora_rank') else optuna.distributions.FloatDistribution(*v,log=(k=='learning_rate'))) for k,v in space.items()}
        study=optuna.create_study(direction='minimize')
        for trial in complete:
            study.add_trial(optuna.trial.create_trial(params={k:trial['params'][k] for k in space},distributions=distributions,value=trial['validation_loss']))
        try:
            values=optuna.importance.get_param_importances(study,evaluator=optuna.importance.PedAnovaImportanceEvaluator(target_quantile=0.2))
        except (ValueError,RuntimeError,ZeroDivisionError) as exc:
            return {'count':len(complete),'importance':None,'message':f'Importance unavailable for these trials: {exc}'}
        if not values or not all(math.isfinite(v) for v in values.values()):
            return {'count':len(complete),'importance':None,'message':'There is not enough variation to estimate importance.'}
        return {'count':len(complete),'importance':values,'method':'PED-ANOVA','top_fraction':0.2}
    trials=[]
    for trial in group['trials']:
        attempt=db.execute('SELECT id FROM job_attempts WHERE run_id=? ORDER BY id DESC LIMIT 1',(trial['id'],)).fetchone()
        if not attempt: continue
        checkpoints=[]
        for row in db.execute("SELECT message FROM job_events WHERE attempt_id=? AND kind='log' AND instr(message, '\"validation_loss\"')>0 ORDER BY id",(attempt['id'],)):
            try:
                event=json.loads(row['message']); step=event.get('step'); loss=event.get('validation_loss')
                if event.get('event')=='checkpoint' and type(step) is int and step>0 and type(loss) in (int,float) and math.isfinite(loss): checkpoints.append({'step':step,'loss':loss})
            except (ValueError,TypeError,AttributeError): pass
        actual=None
        for row in db.execute("SELECT message FROM job_events WHERE attempt_id=? AND kind='log' AND (instr(message, '\"step\"')>0 OR instr(message, '\"completed_steps\"')>0) ORDER BY id DESC",(attempt['id'],)):
            try:
                event=json.loads(row['message']); step=event.get('completed_steps',event.get('step'))
                if type(step) is int and step>0: actual=step; break
            except (ValueError,TypeError,AttributeError): pass
        if checkpoints:
            best=min(checkpoints,key=lambda p:p['loss'])
            trials.append({'id':trial['id'],'number':trial['number'],'status':trial['display_status'],'params':trial['params'],'config':trial['config'],'validation_loss':trial['validation_loss'],'checkpoints':checkpoints,'best_step':best['step'],'best_loss':best['loss'],'actual_steps':actual,'planned_steps':trial['config'].get('steps'),'pruned_at_step':trial['pruned_at_step']})
    return {'trials':trials}


def list_summary(db, project_id, study_id):
    """Small card summary; trial details and artifacts are loaded on demand."""
    study=db.execute('SELECT * FROM optimization_studies WHERE id=? AND project_id=? AND deleted_at IS NULL',(study_id,project_id)).fetchone()
    if not study: raise LookupError('Optimization study not found')
    value=dict(study); value['search_space']=json.loads(value['search_space'])
    # One compact query per study. The existing partial validation index
    # makes each correlated lookup read checkpoints rather than step logs.
    trials=db.execute("""SELECT t.number,t.pruned_at_step,r.status,r.pause_requested,r.pause_acknowledged,
        CASE WHEN r.status='completed' THEN
          CASE WHEN json_extract(r.config,'$.checkpoint_policy')='best_latest' THEN
            (SELECT MIN(json_extract(e.message,'$.validation_loss')) FROM job_events e
             WHERE e.attempt_id=a.id AND e.kind='log' AND instr(e.message, '"validation_loss"')>0
             AND CASE WHEN json_valid(e.message) THEN json_type(e.message,'$.validation_loss') IN ('integer','real') ELSE 0 END)
          ELSE
            (SELECT json_extract(e.message,'$.validation_loss') FROM job_events e
             WHERE e.attempt_id=a.id AND e.kind='log' AND instr(e.message, '"validation_loss"')>0
             AND CASE WHEN json_valid(e.message) THEN json_type(e.message,'$.validation_loss') IN ('integer','real') ELSE 0 END ORDER BY e.id DESC LIMIT 1)
          END
        END AS validation_loss
        FROM optimization_trials t JOIN runs r ON r.id=t.run_id
        LEFT JOIN job_attempts a ON a.id=(SELECT MAX(a2.id) FROM job_attempts a2 WHERE a2.run_id=r.id)
        WHERE t.study_id=? ORDER BY t.number""",(study_id,)).fetchall()
    completed=pruned=finished=0; best=None; current=None
    for row in trials:
        status=row['status']; is_pruned=row['pruned_at_step'] is not None and status in ('cancelled','cancelling')
        if status in ('completed','failed','cancelled','interrupted'): finished+=1
        if is_pruned and status=='cancelled': pruned+=1
        if status=='completed':
            completed+=1
            loss=row['validation_loss']
            if type(loss) in (int,float) and math.isfinite(loss) and (best is None or loss<best): best=loss
        if current is None and status in ('queued','preparing','running','cancelling'):
            current={'number':row['number'],'display_status':'pruning' if is_pruned else status,'pause_requested':row['pause_requested'],'pause_acknowledged':row['pause_acknowledged']}
    return {'study':value,'summary':{'total':len(trials),'completed':completed,'pruned':pruned,'finished':finished,'best_loss':best,'active':current}}


def prune_adapters(db, project_id, study_id):
    """Remove lesser trial weights while retaining metrics, logs and evaluations."""
    from . import storage_cleanup
    storage_cleanup.install(db)
    group=details(db,project_id,study_id)
    ranked=[t for t in group['trials'] if t['status']=='completed' and t['adapter_available'] and t['validation_loss'] is not None]
    if not ranked: raise ValueError('No completed adapter with a validation score is available to keep')
    best=min(ranked,key=lambda t:t['validation_loss'])
    candidates=[t for t in group['trials'] if t['id']!=best['id'] and t['has_weights'] and t['status'] not in ('queued','preparing','running','cancelling') and t['validation_loss'] is not None]
    attempts=[]
    for trial in candidates:
        rows=db.execute('SELECT id FROM job_attempts WHERE run_id=?',(trial['id'],)).fetchall()
        attempts.extend(row['id'] for row in rows)
    if attempts:
        for attempt in attempts:
            if db.execute("SELECT 1 FROM job_attempts WHERE id=? AND state IN ('preparing','running','cancelling')",(attempt,)).fetchone():
                raise ValueError('Wait for active training attempts to finish')
        for task in db.execute("SELECT state,payload FROM worker_tasks WHERE state IN ('queued','running','cancelling')"):
            try: ref=json.loads(task['payload']).get('adapter_attempt_id')
            except (ValueError,AttributeError): ref=None
            if ref in attempts: raise ValueError('Wait for evaluations using these adapters to finish')
        for attempt in attempts:
            db.execute('INSERT OR IGNORE INTO adapter_cleanup_queue(attempt_id) VALUES (?)',(attempt,))
            rows=db.execute('SELECT name FROM job_artifacts WHERE attempt_id=?',(attempt,)).fetchall()
            names=[row['name'] for row in rows if row['name'].startswith('adapter/') or row['name'].startswith('checkpoint-')]
            db.executemany('DELETE FROM job_artifacts WHERE attempt_id=? AND name=?',[(attempt,name) for name in names])
    return {'kept_run_id':best['id'],'removed_trials':len(candidates)}


def score_info(db, run_id, config):
    attempt = db.execute('SELECT id FROM job_attempts WHERE run_id=? ORDER BY id DESC LIMIT 1', (run_id,)).fetchone()
    if not attempt: return None
    losses = []
    for row in db.execute("SELECT id,created_at,message FROM job_events WHERE attempt_id=? AND kind='log' AND instr(message, '\"validation_loss\"') > 0 ORDER BY id", (attempt['id'],)):
        try:
            value = json.loads(row['message']).get('validation_loss')
            if type(value) in (int, float) and math.isfinite(value): losses.append((value,row['id'],row['created_at']))
        except (ValueError, TypeError, AttributeError): pass
    if not losses: return None
    loss=min(item[0] for item in losses) if config.get('checkpoint_policy') == 'best_latest' else losses[-1][0]
    return {'loss':loss, 'event_id':losses[-1][1], 'recorded_at':losses[-1][2]}


def pruned_score_info(db, run_id, pruned_at_step):
    """Return the last checkpoint at or before pruning, not a completed score."""
    attempt = db.execute('SELECT id FROM job_attempts WHERE run_id=? ORDER BY id DESC LIMIT 1', (run_id,)).fetchone()
    if not attempt or type(pruned_at_step) is not int:
        return None
    for row in db.execute("SELECT id,created_at,message FROM job_events WHERE attempt_id=? AND kind='log' AND instr(message, ?) > 0 ORDER BY id DESC", (attempt['id'], '"validation_loss"')):
        try:
            event=json.loads(row['message']); value=event.get('validation_loss'); step=event.get('step')
            if event.get('event') == 'checkpoint' and type(step) is int and step <= pruned_at_step and type(value) in (int,float) and math.isfinite(value):
                return {'loss':value, 'event_id':row['id'], 'recorded_at':row['created_at']}
        except (ValueError, TypeError, AttributeError): pass
    return None


def start(db, project_id, study_id):
    group = details(db, project_id, study_id)
    if group['study']['state'] != 'draft': raise ValueError('Only a draft study can be started')
    # Validate queue restrictions against the frozen template without creating a job.
    source = db.execute('SELECT * FROM runs WHERE id=?', (group['study']['source_run_id'],)).fetchone()
    if not db.execute('SELECT 1 FROM versions WHERE id=? AND project_id=? AND deleted_at IS NULL', (source['version_id'], project_id)).fetchone():
        raise ValueError('Dataset snapshot is no longer available')
    db.execute("UPDATE optimization_studies SET state='running',started_at=CURRENT_TIMESTAMP WHERE id=?", (study_id,))


def set_pause(db, project_id, study_id, pause):
    group = details(db, project_id, study_id)
    expected = 'running' if pause else 'paused'
    if group['study']['state'] != expected: raise ValueError('Study cannot change pause state')
    for trial in group['trials']:
        if trial['status'] in ('queued', 'preparing', 'running') and bool(trial['pause_requested']) != pause:
            jobs.set_pause(db, project_id, trial['id'], pause, from_study=True)
    if pause:
        db.execute("UPDATE optimization_studies SET state='paused',paused_at=CURRENT_TIMESTAMP WHERE id=?", (study_id,))
    else:
        db.execute("UPDATE optimization_studies SET state='running', started_at=datetime(started_at, '+' || MAX(0, CAST((julianday(COALESCE((SELECT value FROM app_settings WHERE key='queue_paused_at'), CURRENT_TIMESTAMP))-julianday(paused_at))*86400 AS INTEGER)) || ' seconds'), paused_at=NULL WHERE id=?", (study_id,))


def cancel(db, project_id, study_id):
    group = details(db, project_id, study_id)
    if group['study']['state'] not in ('draft', 'running', 'paused'): raise ValueError('Study is not active')
    db.execute("UPDATE optimization_studies SET state='cancelled' WHERE id=?", (study_id,))
    for trial in group['trials']:
        if trial['status'] in ('queued', 'preparing', 'running'):
            jobs.cancel_run(db, project_id, trial['id'])


def sample_parameters(sampler_name, space, observations, seed, exploration_rate=0):
    """Reconstruct Optuna observations and suggest one parameter set."""
    import optuna
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    distributions={key:(optuna.distributions.IntDistribution(*limits) if key in ('steps','lora_rank') else optuna.distributions.FloatDistribution(*limits,log=(key=='learning_rate'))) for key,limits in space.items()}
    explore=random.Random(seed).random() < exploration_rate
    if sampler_name=='gaussian' and not explore:
        import torch
        torch.set_num_threads(1)
    sampler=(optuna.samplers.RandomSampler(seed=seed) if explore else
             optuna.samplers.GPSampler(seed=seed,n_startup_trials=5) if sampler_name=='gaussian'
             else optuna.samplers.TPESampler(seed=seed,n_startup_trials=5))
    study=optuna.create_study(direction='minimize',sampler=sampler)
    for observation in observations:
        kwargs={'params':observation['params'],'distributions':distributions}
        if 'value' in observation: kwargs['value']=observation['value']
        else: kwargs.update(state=optuna.trial.TrialState.PRUNED,intermediate_values=observation['intermediate'])
        study.add_trial(optuna.trial.create_trial(**kwargs))
    sample=study.ask()
    return {key:(sample.suggest_int(key,*limits) if key in ('steps','lora_rank') else sample.suggest_float(key,*limits,log=(key=='learning_rate'))) for key,limits in space.items()}


def schedule(db):
    """Called only while the job-claim transaction holds the SQLite write lock."""
    install(db)
    if db.execute("SELECT 1 FROM runs WHERE status='queued' AND pause_requested=0 LIMIT 1").fetchone(): return
    studies=db.execute("SELECT * FROM optimization_studies WHERE state='running' AND deleted_at IS NULL ORDER BY id").fetchall()
    db_name=db.execute('PRAGMA database_list').fetchone()['file']
    active_ids={study['id'] for study in studies}
    with _gp_lock:
        for key in list(_gp_pending):
            if key[0]==db_name and key[1] not in active_ids:
                _gp_pending.pop(key)[1].cancel()
    for study in studies:
        group = details(db, study['project_id'], study['id']); trials = group['trials']
        if any(t['status'] in ('draft','queued','preparing','running','cancelling') for t in trials): continue
        expired=study['time_limit_seconds'] is not None and study['started_at'] is not None and db.execute("SELECT datetime(?) <= datetime('now', '-' || ? || ' seconds')",(study['started_at'],study['time_limit_seconds'])).fetchone()[0]
        if expired or len(trials) >= study['trial_limit']:
            db.execute("UPDATE optimization_studies SET state='completed',completion_reason=? WHERE id=?", ('time_budget' if expired else 'trial_limit',study['id'])); continue
        space = group['study']['search_space']
        observations=[]
        for trial in trials:
            if trial['status'] == 'completed' and trial['validation_loss'] is not None:
                observations.append({'params':trial['params'],'value':trial['validation_loss']})
            elif trial['display_status'] == 'pruned':
                values={step:loss for step,loss in intermediate_values(db,trial['id']).items() if step<=trial['pruned_at_step']}
                if values: observations.append({'params':trial['params'],'intermediate':values})
        seed=study['id'] * 1000 + len(trials)
        if study['sampler']=='gaussian':
            # Computing a Gaussian process can take seconds. Keep it off the
            # claim transaction; the worker polls again when it is ready.
            key=(db_name,study['id'])
            signature=canonical({'source_run_id':study['source_run_id'],'space':space,'observations':observations,'seed':seed,'exploration_rate':study['exploration_rate']})
            with _gp_lock:
                pending=_gp_pending.get(key)
                if not pending or pending[0]!=signature:
                    if pending and not pending[1].done():
                        return
                    _gp_pending[key]=(signature,_gp_executor.submit(sample_parameters,'gaussian',space,observations,seed,study['exploration_rate']))
                    return
                future=pending[1]
                if not future.done(): return
                del _gp_pending[key]
            try:
                params=future.result()
            except Exception:
                logging.exception('Gaussian sampler failed for study %s', study['id'])
                db.execute("UPDATE optimization_studies SET state='failed',completion_reason='sampler_failed' WHERE id=?",(study['id'],))
                return
        else:
            params=sample_parameters('tpe',space,observations,seed,study['exploration_rate'])
        source = db.execute('SELECT * FROM runs WHERE id=?', (study['source_run_id'],)).fetchone()
        config = json.loads(source['config']); config.update(params)
        number = max((t['number'] for t in trials),default=0) + 1
        rid = db.execute("INSERT INTO runs(id,project_id,version_id,name,base_model,config,status) VALUES (?,?,?,?,?,?,'draft')", (jobs.next_run_id(db), study['project_id'], source['version_id'], f"{study['name']} · trial {number}", source['base_model'], canonical(config))).lastrowid
        db.execute('INSERT INTO optimization_trials(study_id,number,run_id,params) VALUES (?,?,?,?)', (study['id'], number, rid, canonical(params)))
        try:
            jobs.queue_run(db, study['project_id'], rid)
        except (ValueError, LookupError) as exc:
            db.execute("UPDATE runs SET status='failed' WHERE id=?", (rid,))
            db.execute("UPDATE optimization_studies SET state='failed' WHERE id=?", (study['id'],))
            db.execute("INSERT INTO job_attempts(run_id,lease_hash,state,error) VALUES (?,?,?,?)", (rid, '', 'failed', str(exc)[:4000]))
        return


def intermediate_values(db, run_id):
    attempt = db.execute('SELECT id FROM job_attempts WHERE run_id=? ORDER BY id DESC LIMIT 1', (run_id,)).fetchone()
    if not attempt: return {}
    values = {}
    for row in db.execute("SELECT message FROM job_events WHERE attempt_id=? AND kind='log' AND instr(message, '\"validation_loss\"') > 0 ORDER BY id", (attempt['id'],)):
        try:
            event=json.loads(row['message']); step=event.get('step'); loss=event.get('validation_loss')
            if event.get('event')=='checkpoint' and type(step) is int and step>=0 and type(loss) in (int,float) and math.isfinite(loss):
                values[step]=loss
        except (ValueError, TypeError, AttributeError): pass
    return values


def maybe_prune(db, attempt_id, events):
    """Stop an unpromising Optuna trial after a recorded validation checkpoint."""
    has_checkpoint=False
    for event in events:
        try:
            data=json.loads(event.get('message',''))
            if isinstance(data,dict) and data.get('event')=='checkpoint' and type(data.get('step')) is int and type(data.get('validation_loss')) in (int,float) and math.isfinite(data['validation_loss']):
                has_checkpoint=True; break
        except (ValueError,TypeError,AttributeError): pass
    if not has_checkpoint: return
    install(db)
    row=db.execute("""SELECT t.study_id,t.run_id,s.project_id,r.config FROM job_attempts a
        JOIN optimization_trials t ON t.run_id=a.run_id JOIN optimization_studies s ON s.id=t.study_id
        JOIN runs r ON r.id=t.run_id WHERE a.id=? AND a.state='running' AND r.status='running'
        AND s.state='running' AND s.deleted_at IS NULL AND t.pruned_at_step IS NULL""",(attempt_id,)).fetchone()
    if not row: return
    config=json.loads(row['config']); current=intermediate_values(db,row['run_id'])
    if not current or max(current)>=config.get('steps',0): return
    patience=config.get('early_stopping_patience',0); reference=float('inf'); stale=0
    for loss in (current[key] for key in sorted(current)):
        if loss < reference - config.get('early_stopping_min_delta',0): reference=loss; stale=0
        else: stale+=1
    if patience and stale>=patience: return  # The trainer is completing with its best checkpoint.
    group=details(db,row['project_id'],row['study_id'])
    completed=[t for t in group['trials'] if t['status']=='completed' and t['validation_loss'] is not None]
    if len(completed)<3: return
    import optuna
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    # Short trials should be eligible too, but only after a meaningful amount
    # of training and (for current configurations) two validation checkpoints.
    warmup = max(1, math.ceil(config['steps'] * .25))
    if config.get('eval_interval') and len(current) < 2: return
    study=optuna.create_study(direction='minimize',pruner=optuna.pruners.MedianPruner(n_startup_trials=3,n_warmup_steps=warmup,n_min_trials=3))
    for trial in completed:
        study.add_trial(optuna.trial.create_trial(value=trial['validation_loss'],intermediate_values=intermediate_values(db,trial['id'])))
    candidate=study.ask()
    for step,loss in sorted(current.items()): candidate.report(loss,step)
    if candidate.should_prune():
        step=max(current)
        db.execute('UPDATE optimization_trials SET pruned_at_step=? WHERE run_id=? AND pruned_at_step IS NULL',(step,row['run_id']))
        jobs.cancel_run(db,row['project_id'],row['run_id'])
        db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'state',?)",(attempt_id,f'Optuna pruned at step {step}: validation loss exceeded the median of completed trials'))
