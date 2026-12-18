"""Project-scoped chat records; worker tasks remain the execution source of truth."""
from . import storage_cleanup

ACTIVE = ('queued', 'running', 'cancelling')


def install(db):
    db.execute('''CREATE TABLE IF NOT EXISTS chat_presence (
        token TEXT PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    db.execute('''CREATE TABLE IF NOT EXISTS chat_conversations (
        id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        title TEXT NOT NULL DEFAULT 'New conversation', system_prompt TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    db.execute('''CREATE TABLE IF NOT EXISTS chat_turns (
        id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER NOT NULL REFERENCES chat_conversations(id) ON DELETE CASCADE,
        task_id INTEGER REFERENCES worker_tasks(id) ON DELETE SET NULL, request_key TEXT NOT NULL,
        input TEXT NOT NULL, output TEXT, state TEXT NOT NULL DEFAULT 'queued', error TEXT NOT NULL DEFAULT '',
        model TEXT NOT NULL, revision TEXT NOT NULL, adapter_run_id INTEGER, adapter_attempt_id INTEGER, adapter_name TEXT,
        stream_seq INTEGER NOT NULL DEFAULT 0, regenerate_of INTEGER REFERENCES chat_turns(id) ON DELETE SET NULL,
        request_hash TEXT NOT NULL DEFAULT '', system_prompt TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(conversation_id,request_key))''')
    if 'stream_seq' not in {row['name'] for row in db.execute('PRAGMA table_info(chat_turns)')}:
        db.execute('ALTER TABLE chat_turns ADD COLUMN stream_seq INTEGER NOT NULL DEFAULT 0')
    if 'regenerate_of' not in {row['name'] for row in db.execute('PRAGMA table_info(chat_turns)')}:
        db.execute('ALTER TABLE chat_turns ADD COLUMN regenerate_of INTEGER REFERENCES chat_turns(id) ON DELETE SET NULL')
    if 'request_hash' not in {row['name'] for row in db.execute('PRAGMA table_info(chat_turns)')}:
        db.execute("ALTER TABLE chat_turns ADD COLUMN request_hash TEXT NOT NULL DEFAULT ''")
    if 'system_prompt' not in {row['name'] for row in db.execute('PRAGMA table_info(chat_turns)')}:
        db.execute("ALTER TABLE chat_turns ADD COLUMN system_prompt TEXT NOT NULL DEFAULT ''")
    db.execute('CREATE INDEX IF NOT EXISTS chat_conversations_project ON chat_conversations(project_id,updated_at DESC,id DESC)')
    db.execute('CREATE INDEX IF NOT EXISTS chat_turns_conversation ON chat_turns(conversation_id,id)')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS chat_turns_task ON chat_turns(task_id) WHERE task_id IS NOT NULL')


def get(db, project_id, conversation_id):
    row=db.execute('SELECT * FROM chat_conversations WHERE id=? AND project_id=?',(conversation_id,project_id)).fetchone()
    if not row: raise LookupError('Conversation not found')
    return row


def title(value):
    if not isinstance(value,str) or not value.strip() or len(value.strip())>120: raise ValueError('Enter a conversation name of 1 to 120 characters')
    return value.strip()


def conversation_turns(db, conversation_id, limit=20, before=None):
    args=[conversation_id]
    where='c.conversation_id=?'
    if before is not None:
        where+=' AND c.id<?'; args.append(before)
    args.append(limit+1)
    rows=db.execute('''SELECT c.*,COALESCE(t.state,c.state) AS current_state,COALESCE(t.error,c.error) AS current_error
        FROM chat_turns c LEFT JOIN worker_tasks t ON t.id=c.task_id WHERE '''+where+' ORDER BY c.id DESC LIMIT ?',args).fetchall()
    more=len(rows)>limit; rows=rows[:limit]
    return [dict(row) for row in reversed(rows)],more


def remove(db, project_id, conversation_id):
    get(db,project_id,conversation_id)
    if db.execute("SELECT 1 FROM chat_turns c JOIN worker_tasks t ON t.id=c.task_id WHERE c.conversation_id=? AND t.state IN ('queued','running','cancelling')",(conversation_id,)).fetchone():
        raise ValueError('Stop or finish this conversation’s active request before deleting it')
    ids=[r['task_id'] for r in db.execute('SELECT task_id FROM chat_turns WHERE conversation_id=? AND task_id IS NOT NULL',(conversation_id,))]
    storage_cleanup.install(db)
    for task_id in ids:
        db.execute('INSERT OR IGNORE INTO task_cleanup_queue(task_id) VALUES (?)',(task_id,))
        db.execute('DELETE FROM worker_tasks WHERE id=? AND kind=\'playground\' AND project_id=?',(task_id,project_id))
    db.execute('DELETE FROM chat_conversations WHERE id=?',(conversation_id,))
