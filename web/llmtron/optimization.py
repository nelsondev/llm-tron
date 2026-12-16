"""Sequential Optuna studies using the existing transactional training queue."""
import json
import math
from . import jobs
from .store import canonical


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
    if 'pruned_at_step' not in {r['name'] for r in db.execute('PRAGMA table_info(optimization_trials)')}:
        db.execute('ALTER TABLE optimization_trials ADD COLUMN pruned_at_step INTEGER')
    columns={r['name'] for r in db.execute('PRAGMA table_info(optimization_studies)')}
    if 'time_limit_seconds' not in columns: db.execute('ALTER TABLE optimization_studies ADD COLUMN time_limit_seconds INTEGER')
    if 'started_at' not in columns: db.execute('ALTER TABLE optimization_studies ADD COLUMN started_at TEXT')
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
    if time_limit is not None and (type(time_limit) is not int or not 300 <= time_limit <= 604800):
        raise ValueError('Time budget must be between 5 minutes and 7 days')
    if type(limit) is not int or not 2 <= limit <= 96:
        raise ValueError('Choose between 2 and 96 trials')
    if not isinstance(space, dict) or not space or set(space) - {'steps', 'learning_rate', 'lora_rank', 'lora_dropout', 'weight_decay'}:
        raise ValueError('Choose at least one supported optimization parameter')
    bounds = {'steps': (1, 10000), 'learning_rate': (0.000001, 0.001), 'lora_rank': (1, 64), 'lora_dropout': (0, .5), 'weight_decay': (0, 1)}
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
    return db.execute('INSERT INTO optimization_studies(project_id,source_run_id,name,search_space,trial_limit,time_limit_seconds) VALUES (?,?,?,?,?,?)', (project_id, source_id, name.strip(), canonical(normalized), limit,time_limit)).lastrowid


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
        result = score_info(db, trial['id'], trial['config']) if trial['status'] == 'completed' else None
        trial['validation_loss'] = result['loss'] if result else None
        trial['validation_event_id'] = result['event_id'] if result else None
        trial['validation_recorded_at'] = result['recorded_at'] if result else None
        trials.append(trial)
    return {'study': value, 'trials': trials}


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


def start(db, project_id, study_id):
    group = details(db, project_id, study_id)
    if group['study']['state'] != 'draft': raise ValueError('Only a draft study can be started')
    # Validate queue restrictions against the frozen template without creating a job.
    source = db.execute('SELECT * FROM runs WHERE id=?', (group['study']['source_run_id'],)).fetchone()
    if not db.execute('SELECT 1 FROM versions WHERE id=? AND project_id=? AND deleted_at IS NULL', (source['version_id'], project_id)).fetchone():
        raise ValueError('Dataset snapshot is no longer available')
    db.execute("UPDATE optimization_studies SET state='running',started_at=CURRENT_TIMESTAMP WHERE id=?", (study_id,))


def cancel(db, project_id, study_id):
    group = details(db, project_id, study_id)
    if group['study']['state'] not in ('draft', 'running'): raise ValueError('Study is not active')
    db.execute("UPDATE optimization_studies SET state='cancelled' WHERE id=?", (study_id,))
    for trial in group['trials']:
        if trial['status'] in ('queued', 'preparing', 'running'):
            jobs.cancel_run(db, project_id, trial['id'])


def schedule(db):
    """Called only while the job-claim transaction holds the SQLite write lock."""
    install(db)
    if db.execute("SELECT 1 FROM runs WHERE status='queued' LIMIT 1").fetchone(): return
    for study in db.execute("SELECT * FROM optimization_studies WHERE state='running' AND deleted_at IS NULL ORDER BY id").fetchall():
        group = details(db, study['project_id'], study['id']); trials = group['trials']
        if any(t['status'] in ('draft','queued','preparing','running','cancelling') for t in trials): continue
        expired=study['time_limit_seconds'] is not None and study['started_at'] is not None and db.execute("SELECT datetime(?) <= datetime('now', '-' || ? || ' seconds')",(study['started_at'],study['time_limit_seconds'])).fetchone()[0]
        if expired or len(trials) >= study['trial_limit']:
            db.execute("UPDATE optimization_studies SET state='completed',completion_reason=? WHERE id=?", ('time_budget' if expired else 'trial_limit',study['id'])); continue
        import optuna
        optuna.logging.set_verbosity(optuna.logging.WARNING)
        space = group['study']['search_space']
        distributions = {key: (optuna.distributions.IntDistribution(*limits) if key in ('steps', 'lora_rank') else optuna.distributions.FloatDistribution(*limits, log=(key == 'learning_rate'))) for key, limits in space.items()}
        sampler = optuna.samplers.TPESampler(seed=study['id'] * 1000 + len(trials), n_startup_trials=5)
        opt = optuna.create_study(direction='minimize', sampler=sampler)
        for trial in trials:
            if trial['validation_loss'] is not None:
                opt.add_trial(optuna.trial.create_trial(params=trial['params'], distributions=distributions, value=trial['validation_loss']))
            elif trial['display_status'] == 'pruned':
                # Preserve real intermediate observations for TPE; never use failed
                # or manually cancelled runs as if they were successful trials.
                values = intermediate_values(db, trial['id'])
                if values:
                    opt.add_trial(optuna.trial.create_trial(params=trial['params'], distributions=distributions,
                        state=optuna.trial.TrialState.PRUNED, intermediate_values=values))
        sample = opt.ask()
        params = {key: (sample.suggest_int(key, *limits) if key in ('steps', 'lora_rank') else sample.suggest_float(key, *limits, log=(key == 'learning_rate'))) for key, limits in space.items()}
        source = db.execute('SELECT * FROM runs WHERE id=?', (study['source_run_id'],)).fetchone()
        config = json.loads(source['config']); config.update(params)
        number = len(trials) + 1
        rid = db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,?,?,?,?,'draft')", (study['project_id'], source['version_id'], f"{study['name']} · trial {number}", source['base_model'], canonical(config))).lastrowid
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
    warmup = max(1, min(60, math.ceil(config['steps'] * .25)))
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
