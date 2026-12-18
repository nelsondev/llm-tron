"""Transactional job state primitives for the authenticated GPU worker.

The control API is responsible for authenticating callers before using them.
"""
import json
import secrets
from .store import digest
from .validation import cross_split_warnings, validate_label


class JobConflict(ValueError):
    """A requested transition is invalid for the current job state."""


def install(db):
    db.execute('''CREATE TABLE IF NOT EXISTS job_attempts (
        id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id),
        lease_hash TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, error TEXT NOT NULL DEFAULT '')''')
    db.execute('''CREATE TABLE IF NOT EXISTS job_artifacts (id INTEGER PRIMARY KEY, attempt_id INTEGER NOT NULL REFERENCES job_attempts(id), name TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL, UNIQUE(attempt_id,name))''')
    db.execute('''CREATE TABLE IF NOT EXISTS job_events (
        id INTEGER PRIMARY KEY, attempt_id INTEGER NOT NULL REFERENCES job_attempts(id),
        kind TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    if 'event_key' not in {r['name'] for r in db.execute('PRAGMA table_info(job_events)')}:
        db.execute('ALTER TABLE job_events ADD COLUMN event_key TEXT')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS job_events_idempotency ON job_events(attempt_id,event_key) WHERE event_key IS NOT NULL')
    columns = {r['name'] for r in db.execute('PRAGMA table_info(runs)')}
    if 'pause_requested' not in columns: db.execute('ALTER TABLE runs ADD COLUMN pause_requested INTEGER NOT NULL DEFAULT 0')
    if 'pause_acknowledged' not in columns: db.execute('ALTER TABLE runs ADD COLUMN pause_acknowledged INTEGER NOT NULL DEFAULT 0')
    from . import storage_cleanup
    storage_cleanup.install(db)
    db.execute('CREATE TABLE IF NOT EXISTS attempt_counter (id INTEGER PRIMARY KEY CHECK(id=1), value INTEGER NOT NULL)')
    if not db.execute('SELECT 1 FROM attempt_counter WHERE id=1').fetchone():
        db.execute('INSERT OR IGNORE INTO attempt_counter(id,value) SELECT 1,COALESCE(MAX(id),0) FROM job_attempts')
    db.execute('CREATE TABLE IF NOT EXISTS run_counter (id INTEGER PRIMARY KEY CHECK(id=1), value INTEGER NOT NULL)')
    if not db.execute('SELECT 1 FROM run_counter WHERE id=1').fetchone():
        db.execute('INSERT OR IGNORE INTO run_counter(id,value) SELECT 1,COALESCE(MAX(id),0) FROM runs')
    db.execute('CREATE INDEX IF NOT EXISTS runs_project_order ON runs(project_id,id DESC)')
    db.execute("CREATE INDEX IF NOT EXISTS runs_queue_order ON runs(status,id) WHERE deleted_at IS NULL")
    db.execute('CREATE INDEX IF NOT EXISTS job_attempts_run_order ON job_attempts(run_id,id DESC)')
    db.execute('CREATE INDEX IF NOT EXISTS job_events_attempt_order ON job_events(attempt_id,id)')
    db.execute("""CREATE INDEX IF NOT EXISTS job_events_validation ON job_events(attempt_id,id) WHERE kind='log' AND instr(message, '"validation_loss"') > 0""")


def next_run_id(db):
    """Allocate a persistent ID even after the most recent run was removed."""
    db.execute('UPDATE run_counter SET value=MAX(value,(SELECT COALESCE(MAX(id),0) FROM runs))+1 WHERE id=1')
    return db.execute('SELECT value FROM run_counter WHERE id=1').fetchone()[0]


def queue_run(db, project_id, run_id):
    """Queue an immutable draft. Caller must already authorize the user."""
    run = db.execute('SELECT * FROM runs WHERE id=? AND project_id=?', (run_id, project_id)).fetchone()
    if run is None:
        raise LookupError('Run not found')
    if not db.execute('SELECT 1 FROM versions WHERE id=? AND project_id=? AND deleted_at IS NULL', (run['version_id'], project_id)).fetchone():
        raise ValueError('This dataset snapshot was removed; choose another snapshot for a new draft')
    project = db.execute('SELECT task_type FROM projects WHERE id=?', (project_id,)).fetchone()
    if not project or project['task_type'] != 'text':
        raise ValueError('The GPU trainer supports text projects only')
    context = db.execute('SELECT training_block_reason FROM project_context WHERE project_id=?', (project_id,)).fetchone()
    if context and context['training_block_reason']:
        raise ValueError(context['training_block_reason'])
    source_context = db.execute('SELECT split_policy,output_schema FROM project_context WHERE project_id=?', (project_id,)).fetchone()
    if source_context and source_context['split_policy'] in ('preserve', 'preserve_text'):
        rows = db.execute('SELECT split,snapshot FROM version_examples WHERE version_id=?', (run['version_id'],)).fetchall()
        checked = []
        for record in rows:
            if record['split'] not in ('train', 'valid'):
                raise ValueError('Reserved examples cannot enter this training snapshot')
            item = json.loads(record['snapshot'])
            if source_context['split_policy'] == 'preserve':
                validate_label(json.loads(item['output']), json.loads(source_context['output_schema']))
            elif not item['output'].strip():
                raise ValueError('Every training target must be nonempty')
            item['original_split'] = record['split']
            checked.append(item)
        heldout = [dict(row) for row in db.execute('SELECT source_id,input,source_record FROM heldout_examples WHERE project_id=?', (project_id,))]
        if cross_split_warnings(checked, heldout):
            raise ValueError('Possible cross-split duplicates require review before training')
    if run['status'] != 'draft':
        raise JobConflict('Only a draft can be queued')
    setting = db.execute("SELECT value FROM app_settings WHERE key='max_sequence_length'").fetchone()
    if setting and json.loads(run['config']).get('max_seq_length', 512) > int(setting['value']):
        raise ValueError('Run sequence length exceeds the workspace GPU limit in settings')
    if not db.execute("SELECT 1 FROM version_examples WHERE version_id=? AND split='train'", (run['version_id'],)).fetchone():
        raise ValueError('Dataset version has no training examples')
    size = db.execute("SELECT COALESCE(SUM(LENGTH(CAST(snapshot AS BLOB))),0) FROM version_examples WHERE version_id=? AND split IN ('train','valid')", (run['version_id'],)).fetchone()[0]
    if size > 6 * 1024 * 1024:
        raise ValueError('Dataset is too large for this training preset (maximum 6 MiB)')
    updated = db.execute("UPDATE runs SET status='queued' WHERE id=? AND status='draft'", (run_id,))
    if updated.rowcount != 1:
        raise JobConflict('Run changed while queueing')


def queue_paused(db):
    row = db.execute("SELECT value FROM app_settings WHERE key='queue_paused_at'").fetchone()
    return bool(row and row['value'])


def set_queue_paused(db, paused):
    if paused:
        db.execute("INSERT OR IGNORE INTO app_settings(key,value) VALUES ('queue_paused_at',CURRENT_TIMESTAMP)")
    else:
        row = db.execute("SELECT value FROM app_settings WHERE key='queue_paused_at'").fetchone()
        if row:
            db.execute("""UPDATE optimization_studies SET started_at=datetime(started_at, '+' ||
                MAX(0,CAST((julianday('now')-julianday(MAX(started_at,?)))*86400 AS INTEGER)) || ' seconds')
                WHERE state='running' AND started_at IS NOT NULL""", (row['value'],))
            db.execute("""UPDATE optimization_studies SET started_at=datetime(started_at, '+' ||
                MAX(0,CAST((julianday(paused_at)-julianday(MAX(started_at,?)))*86400 AS INTEGER)) || ' seconds')
                WHERE state='paused' AND started_at IS NOT NULL AND paused_at IS NOT NULL""", (row['value'],))
            db.execute("DELETE FROM app_settings WHERE key='queue_paused_at'")


def claim_next(db, worker_capabilities=None):
    """Claim one job under a write lock; never includes final test examples."""
    db.execute('BEGIN IMMEDIATE')
    stale = db.execute("SELECT id,run_id FROM job_attempts WHERE state IN ('preparing','running','cancelling') AND updated_at < datetime('now','-5 minutes')").fetchall()
    for row in stale:
        db.execute("UPDATE job_attempts SET state='interrupted',updated_at=CURRENT_TIMESTAMP WHERE id=?", (row['id'],))
        db.execute("UPDATE runs SET status='interrupted' WHERE id=?", (row['run_id'],))
        db.execute("INSERT INTO job_events(attempt_id,kind,message) VALUES (?,'state','Worker lease expired; exact resume is unavailable')", (row['id'],))
    active = db.execute("SELECT 1 FROM job_attempts WHERE state IN ('preparing','running','cancelling') LIMIT 1").fetchone()
    if active:
        return None
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='worker_tasks'").fetchone() and db.execute("SELECT 1 FROM worker_tasks WHERE state IN ('running','cancelling')").fetchone():
        return None
    if queue_paused(db): return None
    from . import optimization
    optimization.schedule(db)
    capabilities = worker_capabilities or []
    run = next((row for row in db.execute("SELECT * FROM runs WHERE status='queued' AND pause_requested=0 ORDER BY id")
                if not json.loads(row['config']).get('worker_capability') or json.loads(row['config']).get('worker_capability') in capabilities), None)
    if not run:
        return None
    token = secrets.token_urlsafe(32)
    # Never reuse an attempt ID: a disconnected worker may still have an
    # outstanding cleanup request for a previously deleted attempt.
    db.execute('UPDATE attempt_counter SET value=MAX(value,(SELECT COALESCE(MAX(id),0) FROM job_attempts))+1 WHERE id=1')
    attempt_id=db.execute('SELECT value FROM attempt_counter WHERE id=1').fetchone()[0]
    cur = db.execute("INSERT INTO job_attempts (id,run_id,lease_hash,state) VALUES (?,?,?,'preparing')", (attempt_id,run['id'], digest(token)))
    db.execute("UPDATE runs SET status='preparing' WHERE id=?", (run['id'],))
    rows = db.execute("SELECT split,snapshot FROM version_examples WHERE version_id=? AND split IN ('train','valid') ORDER BY example_id", (run['version_id'],)).fetchall()
    config = json.loads(run['config'])
    return {'attempt_id': cur.lastrowid, 'lease': token, 'run': dict(run),
            'model_revision': config.get('model_revision'), 'system_prompt': config.get('system_prompt', ''), 'max_seq_length': config.get('max_seq_length', 512), 'evaluation_samples': config.get('evaluation_samples', 8), 'checkpoint_validation':config.get('checkpoint_validation'), 'settings': {key: config[key] for key in ('steps','lora_rank','learning_rate','seed','settings_version','budget_mode','batch_size','gradient_accumulation_steps','epochs','lora_alpha','lora_dropout','weight_decay','l1_regularization','l2_regularization','attention_implementation','scheduler','warmup_ratio','eval_interval','checkpoint_policy','auto_batch_size','auto_sequence_length','early_stopping_patience','early_stopping_min_delta') if key in config},
            'dataset': [{'split': row['split'], 'example': json.loads(row['snapshot'])} for row in rows]}


def update_attempt(db, attempt_id, lease, state, message=''):
    if not isinstance(lease, str) or not isinstance(message, str) or len(message) > 4000:
        raise ValueError('Invalid attempt update')
    row = db.execute('SELECT * FROM job_attempts WHERE id=?', (attempt_id,)).fetchone()
    if row is None or not secrets.compare_digest(row['lease_hash'], digest(lease)):
        raise PermissionError('Invalid attempt lease')
    if row['state'] == state:
        return
    allowed = {'preparing': {'running', 'failed', 'interrupted', 'cancelled'},
               'running': {'completed', 'failed', 'interrupted', 'cancelled'},
               'cancelling': {'cancelled', 'failed', 'interrupted'}}
    if state not in allowed.get(row['state'], set()):
        raise JobConflict('Invalid job state transition')
    changed = db.execute('UPDATE job_attempts SET state=?,error=?,updated_at=CURRENT_TIMESTAMP WHERE id=? AND state=?',
                         (state, message if state == 'failed' else '', attempt_id, row['state']))
    if changed.rowcount != 1:
        raise JobConflict('Job state changed concurrently')
    db.execute("UPDATE runs SET status=?, pause_requested=CASE WHEN ? IN ('completed','failed','interrupted','cancelled') THEN 0 ELSE pause_requested END, pause_acknowledged=CASE WHEN ? IN ('completed','failed','interrupted','cancelled') THEN 0 ELSE pause_acknowledged END WHERE id=?", (state, state, state, row['run_id']))
    db.execute('INSERT INTO job_events (attempt_id,kind,message) VALUES (?,?,?)', (attempt_id, 'state', message or state))


def cancel_run(db, project_id, run_id):
    row = db.execute('SELECT status FROM runs WHERE id=? AND project_id=? AND deleted_at IS NULL', (run_id, project_id)).fetchone()
    if row is None:
        raise LookupError('Run not found')
    if row['status'] == 'queued':
        db.execute("UPDATE runs SET status='cancelled',pause_requested=0,pause_acknowledged=0 WHERE id=? AND status='queued'", (run_id,))
    elif row['status'] in ('preparing', 'running'):
        db.execute("UPDATE job_attempts SET state='cancelling',updated_at=CURRENT_TIMESTAMP WHERE run_id=? AND state IN ('preparing','running')", (run_id,))
        db.execute("UPDATE runs SET status='cancelling' WHERE id=? AND status IN ('preparing','running')", (run_id,))
    else:
        raise JobConflict('Run cannot be cancelled in its current state')


def set_pause(db, project_id, run_id, pause, from_study=False):
    row = db.execute('SELECT status, pause_requested FROM runs WHERE id=? AND project_id=? AND deleted_at IS NULL', (run_id, project_id)).fetchone()
    if not row: raise LookupError('Run not found')
    if row['status'] not in ('queued', 'preparing', 'running'): raise JobConflict('Only queued or active runs can be paused or resumed')
    if bool(row['pause_requested']) == pause: raise JobConflict('Run is already in the requested state')
    if not pause and not from_study and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='optimization_trials'").fetchone() and db.execute("SELECT 1 FROM optimization_trials t JOIN optimization_studies s ON s.id=t.study_id WHERE t.run_id=? AND s.state='paused'", (run_id,)).fetchone():
        raise JobConflict('Resume the study to resume its trial')
    if pause and row['status'] != 'queued':
        worker = db.execute("SELECT details, (julianday('now')-julianday(last_seen))*86400 AS age FROM worker_status WHERE id=1").fetchone()
        if not worker or worker['age'] >= 90 or 'pause_training_v1' not in json.loads(worker['details']).get('capabilities', []):
            raise JobConflict('The connected worker must be updated to pause an active run')
    db.execute("UPDATE runs SET pause_requested=?, pause_acknowledged=CASE WHEN status='queued' THEN ? ELSE pause_acknowledged END WHERE id=?", (int(pause),int(pause),run_id))


def attempt_status(db, attempt_id, lease):
    if not isinstance(lease, str):
        raise PermissionError('Invalid attempt lease')
    row = db.execute('SELECT * FROM job_attempts WHERE id=?', (attempt_id,)).fetchone()
    if row is None or not secrets.compare_digest(row['lease_hash'], digest(lease)):
        raise PermissionError('Invalid attempt lease')
    if row['state'] in ('preparing', 'running', 'cancelling'):
        db.execute('UPDATE job_attempts SET updated_at=CURRENT_TIMESTAMP WHERE id=?', (attempt_id,))
    return row['state']


def append_events(db, attempt_id, lease, events):
    """Append a bounded, replay-safe batch under one lease check and transaction."""
    if not isinstance(events, list) or not 1 <= len(events) <= 100:
        raise ValueError('Provide 1 to 100 events')
    validated = []
    for event in events:
        if not isinstance(event, dict):
            raise ValueError('Invalid event')
        message, event_key = event.get('message'), event.get('event_key')
        if not isinstance(message, str) or not 1 <= len(message) <= 4000:
            raise ValueError('Invalid event message')
        if event_key is not None and (not isinstance(event_key, str) or len(event_key) != 32 or any(c not in '0123456789abcdef' for c in event_key)):
            raise ValueError('Invalid event key')
        validated.append((attempt_id, 'log', message, event_key))
    state = attempt_status(db, attempt_id, lease)
    if state not in ('preparing', 'running', 'cancelling'):
        raise JobConflict('Job is no longer active')
    db.executemany('INSERT OR IGNORE INTO job_events (attempt_id,kind,message,event_key) VALUES (?, ?, ?, ?)', validated)


def append_event(db, attempt_id, lease, message, event_key=None):
    append_events(db, attempt_id, lease, [{'message':message, 'event_key':event_key}])
