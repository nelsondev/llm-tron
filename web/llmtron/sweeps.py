"""Create bounded, reproducible parameter sweeps from a validated run draft."""
import itertools
import json
import math
from . import jobs
from .store import canonical

LIMIT = 96


def install(db):
    db.execute('CREATE TABLE IF NOT EXISTS sweeps (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, name TEXT NOT NULL, source_run_id INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
    db.execute('CREATE TABLE IF NOT EXISTS sweep_runs (sweep_id INTEGER NOT NULL REFERENCES sweeps(id), run_id INTEGER NOT NULL REFERENCES runs(id), PRIMARY KEY(sweep_id,run_id))')
    if 'deleted_at' not in {r['name'] for r in db.execute('PRAGMA table_info(sweeps)')}:
        db.execute('ALTER TABLE sweeps ADD COLUMN deleted_at TEXT')


def create(db, project_id, data):
    install(db)
    jobs.install(db)
    source = db.execute("SELECT * FROM runs WHERE id=? AND project_id=? AND deleted_at IS NULL", (data.get('source_run_id'), project_id)).fetchone()
    if not source:
        raise ValueError('Choose a run from this project as the template')
    if not json.loads(source['config']).get('model_revision'):
        raise ValueError('The starting run must have a pinned model revision')
    name = data.get('name')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise ValueError('Sweep name must be between 1 and 80 characters')
    grid = data.get('grid')
    if not isinstance(grid, dict):
        raise ValueError('Provide a parameter grid')
    limits = {'steps': lambda v: type(v) is int and 1 <= v <= 10000,
              'lora_rank': lambda v: type(v) is int and (1 <= v <= 64 if json.loads(source['config']).get('settings_version') == 2 else v in (2, 4, 8)),
              'learning_rate': lambda v: type(v) in (int, float) and math.isfinite(v) and 0.000001 <= v <= 0.001,
              'max_seq_length': lambda v: type(v) is int and v in (512, 1024, 2048, 3072),
              'seed': lambda v: type(v) is int and 0 <= v <= 2**31-1}
    if json.loads(source['config']).get('budget_mode') == 'epochs' and 'steps' in grid:
        raise ValueError('Choose step-based training to vary steps in a sweep')
    if not grid or set(grid) - set(limits):
        raise ValueError('Choose supported sweep parameters')
    for key, values in grid.items():
        if not isinstance(values, list) or not values or len(values) > LIMIT or any(not limits[key](v) for v in values) or len(set(values)) != len(values):
            raise ValueError(f'Invalid or duplicate values for {key}')
    count = math.prod(len(values) for values in grid.values())
    if count > LIMIT:
        raise ValueError(f'A sweep can contain at most {LIMIT} runs')
    sid = db.execute('INSERT INTO sweeps(project_id,name,source_run_id) VALUES (?,?,?)', (project_id, name.strip(), source['id'])).lastrowid
    keys = sorted(grid)
    for number, values in enumerate(itertools.product(*(grid[k] for k in keys)), 1):
        config = json.loads(source['config'])
        config.update(dict(zip(keys, values)))
        if config.get('settings_version') != 2:
            config['lora_alpha'] = config.get('lora_rank', 8) * 2
        config['worker_capability'] = 'advanced_training_v1' if config.get('settings_version') == 2 else 'dynamic_model_v1'
        rid = db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,?,?,?,?,'draft')", (project_id, source['version_id'], f'{name.strip()} · {number}', source['base_model'], canonical(config))).lastrowid
        db.execute('INSERT INTO sweep_runs(sweep_id,run_id) VALUES (?,?)', (sid, rid))
    return sid


def details(db, project_id, sweep_id):
    install(db)
    jobs.install(db)
    sweep = db.execute('SELECT * FROM sweeps WHERE id=? AND project_id=? AND deleted_at IS NULL', (sweep_id, project_id)).fetchone()
    if not sweep:
        raise LookupError('Sweep not found')
    runs = []
    for row in db.execute('SELECT r.* FROM sweep_runs s JOIN runs r ON r.id=s.run_id WHERE s.sweep_id=? ORDER BY r.id', (sweep_id,)):
        run = dict(row)
        run['config'] = json.loads(run['config'])
        run['validation_loss'] = None
        run['validation_event_id'] = None
        run['validation_recorded_at'] = None
        run['failure_reason'] = None
        attempt = db.execute('SELECT * FROM job_attempts WHERE run_id=? ORDER BY id DESC LIMIT 1', (run['id'],)).fetchone()
        if attempt:
            run['failure_reason'] = attempt['error'] or None
            for event in db.execute("SELECT id,created_at,message FROM job_events WHERE attempt_id=? AND kind='log' AND instr(message, '\"validation_loss\"') > 0 ORDER BY id DESC", (attempt['id'],)):
                try:
                    value = json.loads(event['message'])
                    if isinstance(value, dict) and type(value.get('validation_loss')) in (int, float) and math.isfinite(value['validation_loss']):
                        run['validation_loss'] = value['validation_loss']
                        run['validation_event_id'] = event['id']
                        run['validation_recorded_at'] = event['created_at']
                        break
                except (ValueError, TypeError):
                    pass
        runs.append(run)
    return {'sweep': dict(sweep), 'runs': runs}


def queue(db, project_id, sweep_id):
    rows = details(db, project_id, sweep_id)['runs']
    if not rows or any(r['status'] != 'draft' or r['deleted_at'] for r in rows):
        raise ValueError('All sweep runs must be active drafts before queueing')
    for run in rows:
        jobs.queue_run(db, project_id, run['id'])


def cancel(db, project_id, sweep_id):
    for run in details(db, project_id, sweep_id)['runs']:
        if run['status'] in ('queued', 'preparing', 'running'):
            jobs.cancel_run(db, project_id, run['id'])
