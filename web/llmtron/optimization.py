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
    return db.execute('INSERT INTO optimization_studies(project_id,source_run_id,name,search_space,trial_limit) VALUES (?,?,?,?,?)', (project_id, source_id, name.strip(), canonical(normalized), limit)).lastrowid


def details(db, project_id, study_id):
    install(db)
    study = db.execute('SELECT * FROM optimization_studies WHERE id=? AND project_id=? AND deleted_at IS NULL', (study_id, project_id)).fetchone()
    if not study:
        raise LookupError('Optimization study not found')
    value = dict(study); value['search_space'] = json.loads(value['search_space'])
    trials = []
    for row in db.execute('SELECT t.number,t.params,r.* FROM optimization_trials t JOIN runs r ON r.id=t.run_id WHERE t.study_id=? ORDER BY t.number', (study_id,)):
        trial = dict(row); trial['params'] = json.loads(trial['params']); trial['config'] = json.loads(trial['config'])
        trial['validation_loss'] = score(db, trial['id'], trial['config']) if trial['status'] == 'completed' else None
        trials.append(trial)
    return {'study': value, 'trials': trials}


def score(db, run_id, config):
    attempt = db.execute('SELECT id FROM job_attempts WHERE run_id=? ORDER BY id DESC LIMIT 1', (run_id,)).fetchone()
    if not attempt: return None
    losses = []
    for row in db.execute("SELECT message FROM job_events WHERE attempt_id=? AND kind='log' AND instr(message, '\"validation_loss\"') > 0 ORDER BY id", (attempt['id'],)):
        try:
            value = json.loads(row['message']).get('validation_loss')
            if type(value) in (int, float) and math.isfinite(value): losses.append(value)
        except (ValueError, TypeError, AttributeError): pass
    return (min(losses) if config.get('checkpoint_policy') == 'best_latest' else losses[-1]) if losses else None


def start(db, project_id, study_id):
    group = details(db, project_id, study_id)
    if group['study']['state'] != 'draft': raise ValueError('Only a draft study can be started')
    # Validate queue restrictions against the frozen template without creating a job.
    source = db.execute('SELECT * FROM runs WHERE id=?', (group['study']['source_run_id'],)).fetchone()
    if not db.execute('SELECT 1 FROM versions WHERE id=? AND project_id=? AND deleted_at IS NULL', (source['version_id'], project_id)).fetchone():
        raise ValueError('Dataset snapshot is no longer available')
    db.execute("UPDATE optimization_studies SET state='running' WHERE id=?", (study_id,))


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
        if len(trials) >= study['trial_limit']:
            db.execute("UPDATE optimization_studies SET state='completed' WHERE id=?", (study['id'],)); continue
        import optuna
        optuna.logging.set_verbosity(optuna.logging.WARNING)
        space = group['study']['search_space']
        distributions = {key: (optuna.distributions.IntDistribution(*limits) if key in ('steps', 'lora_rank') else optuna.distributions.FloatDistribution(*limits, log=(key == 'learning_rate'))) for key, limits in space.items()}
        sampler = optuna.samplers.TPESampler(seed=study['id'] * 1000 + len(trials), n_startup_trials=5)
        opt = optuna.create_study(direction='minimize', sampler=sampler)
        for trial in trials:
            if trial['validation_loss'] is not None:
                opt.add_trial(optuna.trial.create_trial(params=trial['params'], distributions=distributions, value=trial['validation_loss']))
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
