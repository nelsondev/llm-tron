"""Compact progress metadata for the active worker activity."""
import json


def group_progress(db, run_id):
    study = db.execute('''SELECT s.id,s.name,s.trial_limit FROM optimization_trials t
        JOIN optimization_studies s ON s.id=t.study_id
        WHERE t.run_id=? AND s.deleted_at IS NULL LIMIT 1''', (run_id,)).fetchone()
    if study:
        finished = db.execute('''SELECT COUNT(*) FROM optimization_trials t JOIN runs r ON r.id=t.run_id
            WHERE t.study_id=? AND r.status IN ('completed','failed','cancelled','interrupted')''', (study['id'],)).fetchone()[0]
        return {'kind':'optuna','name':study['name'],'completed':finished,'total':study['trial_limit']}
    sweep = db.execute('''SELECT s.id,s.name FROM sweep_runs sr JOIN sweeps s ON s.id=sr.sweep_id
        WHERE sr.run_id=? AND s.deleted_at IS NULL LIMIT 1''', (run_id,)).fetchone()
    if sweep:
        total, finished = db.execute('''SELECT COUNT(*),COALESCE(SUM(CASE WHEN r.status IN
            ('completed','failed','cancelled','interrupted') THEN 1 ELSE 0 END),0)
            FROM sweep_runs sr JOIN runs r ON r.id=sr.run_id WHERE sr.sweep_id=? AND r.deleted_at IS NULL''', (sweep['id'],)).fetchone()
        return {'kind':'sweep','name':sweep['name'],'completed':finished,'total':total}
    return None


def latest_step(db, run_id, recent_events):
    for message in reversed(recent_events):
        try:
            event=json.loads(message)
            step=event.get('step') if isinstance(event,dict) else None
            if type(step) is int and step >= 0: return step
        except (TypeError, ValueError): pass
    attempt=db.execute('SELECT id FROM job_attempts WHERE run_id=? ORDER BY id DESC LIMIT 1',(run_id,)).fetchone()
    if attempt:
        for row in db.execute('''SELECT message FROM job_events WHERE attempt_id=? AND kind='log'
            AND instr(message, '"step"') > 0 ORDER BY id DESC LIMIT 32''',(attempt['id'],)):
            try:
                event=json.loads(row['message']);step=event.get('step') if isinstance(event,dict) else None
                if type(step) is int and step >= 0: return step
            except (TypeError, ValueError): pass
    return 0
