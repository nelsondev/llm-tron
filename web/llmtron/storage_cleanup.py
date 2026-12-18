"""Durable cleanup for explicitly deleted training runs."""
import json
import re
import shutil
from pathlib import Path

ACTIVE = ('queued', 'preparing', 'running', 'cancelling')


def install(db):
    db.execute('''CREATE TABLE IF NOT EXISTS run_cleanup_queue (
        attempt_id INTEGER PRIMARY KEY, web_done INTEGER NOT NULL DEFAULT 0,
        worker_done INTEGER NOT NULL DEFAULT 0)''')
    db.execute('CREATE TABLE IF NOT EXISTS task_cleanup_queue (task_id INTEGER PRIMARY KEY)')
    db.execute('CREATE TABLE IF NOT EXISTS export_cleanup_queue (task_id INTEGER PRIMARY KEY)')
    db.execute('''CREATE TABLE IF NOT EXISTS adapter_cleanup_queue (attempt_id INTEGER PRIMARY KEY, web_done INTEGER NOT NULL DEFAULT 0, worker_done INTEGER NOT NULL DEFAULT 0)''')


def remove_runs(db, run_ids):
    """Remove terminal run metadata in the caller's write transaction.

    Artifact removal is recorded before metadata is deleted, allowing it to be
    retried after a crash or while the worker is offline.
    """
    install(db)
    run_ids = sorted(set(int(value) for value in run_ids))
    if not run_ids:
        return []
    marks=','.join('?' for _ in run_ids)
    rows=db.execute(f'SELECT id,status FROM runs WHERE id IN ({marks})',run_ids).fetchall()
    if len(rows)!=len(run_ids): raise ValueError('A run no longer exists')
    if any(row['status'] in ACTIVE for row in rows): raise ValueError('Wait for active or queued runs to finish')
    if db.execute(f"SELECT 1 FROM optimization_trials t JOIN optimization_studies s ON s.id=t.study_id WHERE t.run_id IN ({marks}) AND s.state='running' AND s.deleted_at IS NULL LIMIT 1",run_ids).fetchone():
        raise ValueError('Wait for the study to finish before deleting a trial')
    db.execute(f'DELETE FROM optimization_trials WHERE run_id IN ({marks})',run_ids)
    if db.execute(f'SELECT 1 FROM optimization_studies WHERE source_run_id IN ({marks}) AND deleted_at IS NULL LIMIT 1',run_ids).fetchone():
        raise ValueError('Remove the study before removing its source run')
    attempts=[r['id'] for r in db.execute(f'SELECT id FROM job_attempts WHERE run_id IN ({marks})',run_ids)]
    if attempts:
        amarks=','.join('?' for _ in attempts)
        # Task payloads can refer to these artifacts. Active work must finish;
        # completed evaluation results are removed alongside their adapter.
        dependent_tasks=[]
        for row in db.execute("SELECT id,state,payload FROM worker_tasks"):
            try: referenced=json.loads(row['payload']).get('adapter_attempt_id')
            except (ValueError,AttributeError): referenced=None
            if referenced in attempts:
                if row['state'] in ACTIVE: raise ValueError('Wait for evaluations using this run to finish')
                dependent_tasks.append(row['id'])
        if dependent_tasks:
            db.execute('UPDATE task_counter SET value=MAX(value,?) WHERE id=1',(max(dependent_tasks),))
            db.executemany('INSERT OR IGNORE INTO task_cleanup_queue(task_id) VALUES (?)',[(x,) for x in dependent_tasks])
            db.executemany('INSERT OR IGNORE INTO export_cleanup_queue(task_id) VALUES (?)',[(x,) for x in dependent_tasks])
            db.executemany('DELETE FROM worker_tasks WHERE id=?',[(x,) for x in dependent_tasks])
        db.execute('UPDATE attempt_counter SET value=MAX(value,?) WHERE id=1',(max(attempts),))
        db.executemany('INSERT OR IGNORE INTO run_cleanup_queue(attempt_id) VALUES (?)',[(x,) for x in attempts])
        db.execute(f'DELETE FROM job_events WHERE attempt_id IN ({amarks})',attempts)
        db.execute(f'DELETE FROM job_artifacts WHERE attempt_id IN ({amarks})',attempts)
        db.execute(f'DELETE FROM job_attempts WHERE id IN ({amarks})',attempts)
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sweep_runs'").fetchone():
        db.execute(f'DELETE FROM sweep_runs WHERE run_id IN ({marks})',run_ids)
    db.execute('UPDATE run_counter SET value=MAX(value,?) WHERE id=1',(max(run_ids),))
    db.execute(f'DELETE FROM runs WHERE id IN ({marks})',run_ids)
    return attempts


def remove_project(db, project_id):
    """Permanently remove one project's records, queueing durable file cleanup.

    Caller holds a write transaction and has installed jobs, tasks and studies.
    Shared models, accounts, other projects and their artifacts are not removed.
    """
    install(db)
    project_id=int(project_id)
    if not db.execute('SELECT 1 FROM projects WHERE id=? AND deleted_at IS NULL',(project_id,)).fetchone():
        raise LookupError('Project not found')
    if db.execute("SELECT 1 FROM runs WHERE project_id=? AND status IN ('queued','preparing','running','cancelling')",(project_id,)).fetchone() or db.execute("SELECT 1 FROM worker_tasks WHERE project_id=? AND state IN ('queued','running','cancelling')",(project_id,)).fetchone():
        raise ValueError('Cancel or finish active and queued work before deleting this project')
    if db.execute("SELECT 1 FROM optimization_studies WHERE project_id=? AND state IN ('running','paused') AND deleted_at IS NULL",(project_id,)).fetchone():
        raise ValueError('Cancel active or paused studies before deleting this project')
    if db.execute('SELECT 1 FROM runs WHERE project_id<>? AND version_id IN (SELECT id FROM versions WHERE project_id=?)',(project_id,project_id)).fetchone():
        raise ValueError('A dataset version is used by another project')
    if db.execute('''SELECT 1 FROM optimization_studies s WHERE s.project_id<>? AND s.source_run_id IN (SELECT id FROM runs WHERE project_id=?)
        UNION ALL SELECT 1 FROM optimization_trials t JOIN optimization_studies s ON s.id=t.study_id JOIN runs r ON r.id=t.run_id WHERE (s.project_id=? AND r.project_id<>?) OR (s.project_id<>? AND r.project_id=?) LIMIT 1''',(project_id,project_id,project_id,project_id,project_id,project_id)).fetchone():
        raise ValueError('A training study references another project')
    attempt_ids={r['id'] for r in db.execute('SELECT a.id FROM job_attempts a JOIN runs r ON r.id=a.run_id WHERE r.project_id=?',(project_id,))}
    if attempt_ids:
        for task in db.execute('SELECT payload FROM worker_tasks WHERE project_id IS NULL OR project_id<>?',(project_id,)):
            try: attempt=json.loads(task['payload']).get('adapter_attempt_id')
            except (ValueError,TypeError,AttributeError): continue
            if attempt in attempt_ids: raise ValueError('An evaluation in another project uses an adapter from this project')
    task_ids=[r['id'] for r in db.execute('SELECT id FROM worker_tasks WHERE project_id=?',(project_id,))]
    if task_ids:
        db.execute('UPDATE task_counter SET value=MAX(value,?) WHERE id=1',(max(task_ids),))
        db.executemany('INSERT OR IGNORE INTO task_cleanup_queue(task_id) VALUES (?)',[(task,) for task in task_ids])
        db.executemany('INSERT OR IGNORE INTO export_cleanup_queue(task_id) VALUES (?)',[(task,) for task in task_ids])
        db.execute('DELETE FROM worker_tasks WHERE project_id=?',(project_id,))
    db.execute('DELETE FROM optimization_trials WHERE study_id IN (SELECT id FROM optimization_studies WHERE project_id=?)',(project_id,))
    db.execute('DELETE FROM optimization_studies WHERE project_id=?',(project_id,))
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sweeps'").fetchone():
        if db.execute('''SELECT 1 FROM sweeps s WHERE s.project_id<>? AND s.source_run_id IN (SELECT id FROM runs WHERE project_id=?)
            UNION ALL SELECT 1 FROM sweep_runs sr JOIN sweeps s ON s.id=sr.sweep_id JOIN runs r ON r.id=sr.run_id WHERE (s.project_id=? AND r.project_id<>?) OR (s.project_id<>? AND r.project_id=?) LIMIT 1''',(project_id,project_id,project_id,project_id,project_id,project_id)).fetchone():
            raise ValueError('A legacy sweep references another project')
        db.execute('DELETE FROM sweep_runs WHERE sweep_id IN (SELECT id FROM sweeps WHERE project_id=?)',(project_id,))
        db.execute('DELETE FROM sweeps WHERE project_id=?',(project_id,))
    run_ids=[r['id'] for r in db.execute('SELECT id FROM runs WHERE project_id=?',(project_id,))]
    for offset in range(0,len(run_ids),200):
        remove_runs(db,run_ids[offset:offset+200])
    db.execute('DELETE FROM version_examples WHERE version_id IN (SELECT id FROM versions WHERE project_id=?)',(project_id,))
    db.execute('DELETE FROM versions WHERE project_id=?',(project_id,))
    db.execute('DELETE FROM example_sources WHERE example_id IN (SELECT id FROM examples WHERE project_id=?)',(project_id,))
    db.execute('DELETE FROM examples WHERE project_id=?',(project_id,))
    for table in ('imports','project_context','project_prompts','heldout_examples'):
        db.execute('DELETE FROM '+table+' WHERE project_id=?',(project_id,))
    db.execute('DELETE FROM projects WHERE id=?',(project_id,))
    return {'runs':len(run_ids),'tasks':len(task_ids)}


def clean_web(db, data_dir):
    install(db)
    root=Path(data_dir)/'artifacts'
    if root.is_symlink(): return
    for row in db.execute('SELECT attempt_id FROM run_cleanup_queue WHERE web_done=0 ORDER BY attempt_id LIMIT 50').fetchall():
        target=root / str(row['attempt_id'])
        try:
            if target.is_symlink(): target.unlink()
            elif target.exists(): shutil.rmtree(target)
        except OSError:
            continue
        db.execute('UPDATE run_cleanup_queue SET web_done=1 WHERE attempt_id=?',(row['attempt_id'],))
    db.execute('DELETE FROM run_cleanup_queue WHERE web_done=1 AND worker_done=1')
    for row in db.execute('SELECT attempt_id FROM adapter_cleanup_queue WHERE web_done=0 ORDER BY attempt_id LIMIT 50').fetchall():
        target=root / str(row['attempt_id'])
        try:
            if target.is_symlink():
                continue  # Never follow or alter an unexpected artifact root.
            if target.exists():
                for folder in target.iterdir():
                    if folder.name == 'adapter' or re.fullmatch(r'checkpoint-[0-9]+',folder.name):
                        if folder.is_symlink(): folder.unlink()
                        elif folder.is_dir(): shutil.rmtree(folder)
        except OSError:
            continue
        db.execute('UPDATE adapter_cleanup_queue SET web_done=1 WHERE attempt_id=?',(row['attempt_id'],))
    db.execute('DELETE FROM adapter_cleanup_queue WHERE web_done=1 AND worker_done=1')
    export_root=Path(data_dir)/'exports'
    if not export_root.is_symlink():
        for row in db.execute('SELECT task_id FROM export_cleanup_queue ORDER BY task_id LIMIT 50').fetchall():
            try:
                for suffix in ('.part','.zip'):
                    (export_root / (str(row['task_id'])+suffix)).unlink(missing_ok=True)
            except OSError: continue
            db.execute('DELETE FROM export_cleanup_queue WHERE task_id=?',(row['task_id'],))



def compact_old_steps(db):
    """Thin old step logs in small batches, preserving checkpoints and recent logs."""
    db.execute('CREATE TABLE IF NOT EXISTS maintenance_state (name TEXT PRIMARY KEY, last_run TEXT NOT NULL)')
    if db.execute("SELECT 1 FROM maintenance_state WHERE name='old_step_logs' AND last_run > datetime('now','-1 hour')").fetchone():
        return 0
    if db.execute("SELECT 1 FROM job_attempts WHERE state IN ('preparing','running','cancelling') LIMIT 1").fetchone() or db.execute("SELECT 1 FROM worker_tasks WHERE state IN ('running','cancelling') LIMIT 1").fetchone():
        return 0
    # Keep the last 200 events for each attempt and every twentieth old step.
    # Validation/checkpoint, state, error, and non-step logs are untouched.
    rows=db.execute("""SELECT a.id FROM job_attempts a
        WHERE a.state IN ('completed','failed','cancelled','interrupted')
        AND EXISTS (SELECT 1 FROM job_events e WHERE e.attempt_id=a.id AND e.kind='log'
            AND e.created_at < datetime('now','-30 days')
            AND e.id < (SELECT id FROM job_events WHERE attempt_id=a.id ORDER BY id DESC LIMIT 1 OFFSET 199)
            AND CASE WHEN json_valid(e.message) THEN
                json_type(e.message,'$.step')='integer' AND json_type(e.message,'$.loss') IN ('integer','real')
                AND json_type(e.message,'$.event') IS NULL AND CAST(json_extract(e.message,'$.step') AS INTEGER) % 20 != 0
            ELSE 0 END)
        ORDER BY a.id LIMIT 100""").fetchall()
    removed=0
    for row in rows:
        boundary=db.execute('SELECT id FROM job_events WHERE attempt_id=? ORDER BY id DESC LIMIT 1 OFFSET 199',(row['id'],)).fetchone()
        if not boundary: continue
        victims=db.execute('''SELECT id FROM job_events WHERE attempt_id=? AND id<? AND kind='log'
            AND created_at < datetime('now','-30 days') AND
            CASE WHEN json_valid(message) THEN
                json_type(message,'$.step')='integer' AND json_type(message,'$.loss') IN ('integer','real')
                AND json_type(message,'$.event') IS NULL AND CAST(json_extract(message,'$.step') AS INTEGER) % 20 != 0
            ELSE 0 END ORDER BY id LIMIT ?''',(row['id'],boundary['id'],5000-removed)).fetchall()
        db.executemany('DELETE FROM job_events WHERE id=?',[(x['id'],) for x in victims])
        removed += len(victims)
        if removed>=5000: break
    db.execute("INSERT INTO maintenance_state(name,last_run) VALUES ('old_step_logs',datetime('now')) ON CONFLICT(name) DO UPDATE SET last_run=excluded.last_run")
    return removed
