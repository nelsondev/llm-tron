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


def queued_work(db, limit=6):
    """Return bounded, non-content metadata in worker claim priority order."""
    run_count=db.execute("SELECT count(*) FROM runs r JOIN projects p ON p.id=r.project_id WHERE r.status='queued' AND r.deleted_at IS NULL AND p.deleted_at IS NULL").fetchone()[0]
    task_count=db.execute("SELECT count(*) FROM worker_tasks t LEFT JOIN projects p ON p.id=t.project_id WHERE t.state='queued' AND t.deleted_at IS NULL AND (t.project_id IS NULL OR p.deleted_at IS NULL)").fetchone()[0]
    runs=db.execute("""SELECT r.id,r.name,r.project_id,p.name AS project_name,r.pause_requested,
        CASE WHEN json_valid(r.config) THEN json_extract(r.config,'$.worker_capability') END AS required_capability
        FROM runs r JOIN projects p ON p.id=r.project_id WHERE r.status='queued' AND r.deleted_at IS NULL AND p.deleted_at IS NULL ORDER BY r.id LIMIT ?""",(limit,)).fetchall()
    items=[{'type':'training','id':row['id'],'name':row['name'],'project_id':row['project_id'],'project_name':row['project_name'],'paused':bool(row['pause_requested']),'required_capabilities':[row['required_capability']] if row['required_capability'] else []} for row in runs]
    remaining=max(0,limit-len(items))
    if remaining:
        tasks=db.execute("""SELECT t.id,t.kind,t.project_id,p.name AS project_name,(SELECT c.conversation_id FROM chat_turns c WHERE c.task_id=t.id) AS conversation_id,
            CASE WHEN json_valid(t.payload) THEN json_extract(t.payload,'$.compare_base') END AS compare_base,CASE WHEN json_valid(t.payload) THEN json_type(t.payload,'$.messages') END AS has_messages
            FROM worker_tasks t LEFT JOIN projects p ON p.id=t.project_id WHERE t.state='queued' AND t.deleted_at IS NULL
            AND (t.project_id IS NULL OR p.deleted_at IS NULL) ORDER BY t.id LIMIT ?""",(remaining,)).fetchall()
        for row in tasks:
            required=[]
            if row['kind']=='model_export': required.append('merged_export_v1')
            if row['compare_base']: required.append('evaluation_comparison_v1')
            if row['has_messages']: required.append('chat_messages_v1')
            items.append({'type':'task','id':row['id'],'kind':row['kind'],'project_id':row['project_id'],'project_name':row['project_name'],'conversation_id':row['conversation_id'],'required_capabilities':required})
    return {'total':run_count+task_count,'training':run_count,'tasks':task_count,'items':items}


def recent_problem(db):
    """Return a recent terminal failure without response text, logs, or payloads."""
    row=db.execute("""SELECT * FROM (
        SELECT 'training' AS type,r.id,r.name,r.project_id,p.name AS project_name,r.status AS state,a.updated_at,NULL AS conversation_id
        FROM runs r JOIN projects p ON p.id=r.project_id JOIN job_attempts a ON a.id=(SELECT MAX(id) FROM job_attempts WHERE run_id=r.id)
        WHERE r.status IN ('failed','interrupted') AND r.deleted_at IS NULL AND p.deleted_at IS NULL AND a.updated_at>=datetime('now','-1 day')
        UNION ALL
        SELECT 'task' AS type,t.id,t.kind AS name,t.project_id,p.name AS project_name,t.state,t.updated_at,(SELECT c.conversation_id FROM chat_turns c WHERE c.task_id=t.id) AS conversation_id
        FROM worker_tasks t LEFT JOIN projects p ON p.id=t.project_id
        WHERE t.state IN ('failed','interrupted') AND t.deleted_at IS NULL AND (t.project_id IS NULL OR p.deleted_at IS NULL) AND t.updated_at>=datetime('now','-1 day')
        ) ORDER BY updated_at DESC,id DESC LIMIT 1""").fetchone()
    return dict(row) if row else None
