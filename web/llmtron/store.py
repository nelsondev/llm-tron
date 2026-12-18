"""Persistent control-plane operations. Training execution is deliberately absent."""
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


@contextmanager
def database(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.executescript('''
        CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL, task_type TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS project_groups (id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS imports (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), filename TEXT NOT NULL, content TEXT NOT NULL, sha256 TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS examples (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), import_id INTEGER REFERENCES imports(id), input TEXT NOT NULL, output TEXT NOT NULL, label_origin TEXT NOT NULL, review_state TEXT NOT NULL, group_key TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS versions (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), name TEXT NOT NULL, seed TEXT NOT NULL, sha256 TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS version_examples (version_id INTEGER NOT NULL REFERENCES versions(id), example_id INTEGER NOT NULL, split TEXT NOT NULL, snapshot TEXT NOT NULL, PRIMARY KEY(version_id, example_id));
        CREATE TABLE IF NOT EXISTS worker_status (id INTEGER PRIMARY KEY CHECK(id=1), name TEXT NOT NULL, details TEXT NOT NULL, last_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS project_context (project_id INTEGER PRIMARY KEY REFERENCES projects(id), details TEXT NOT NULL, system_prompt TEXT NOT NULL, output_schema TEXT NOT NULL, training_block_reason TEXT NOT NULL DEFAULT '', split_policy TEXT NOT NULL DEFAULT 'standard');
        CREATE TABLE IF NOT EXISTS project_prompts (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), name TEXT NOT NULL, content TEXT NOT NULL, sha256 TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS example_sources (example_id INTEGER PRIMARY KEY REFERENCES examples(id), source_id TEXT NOT NULL, original_split TEXT NOT NULL, source_record TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS heldout_examples (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), source_id TEXT NOT NULL, input TEXT NOT NULL, source_record TEXT NOT NULL, human_output TEXT, reviewer TEXT, reviewed_at TEXT, UNIQUE(project_id,source_id));
        CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), version_id INTEGER NOT NULL REFERENCES versions(id), name TEXT NOT NULL, base_model TEXT NOT NULL, config TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS examples_project_order ON examples(project_id,id)')
    db.execute('CREATE INDEX IF NOT EXISTS examples_import_order ON examples(project_id,import_id,id)')
    db.execute('CREATE TABLE IF NOT EXISTS example_counter (id INTEGER PRIMARY KEY CHECK(id=1), value INTEGER NOT NULL)')
    if not db.execute('SELECT 1 FROM example_counter WHERE id=1').fetchone():
        db.execute('INSERT OR IGNORE INTO example_counter(id,value) SELECT 1,MAX(COALESCE((SELECT MAX(id) FROM examples),0),COALESCE((SELECT MAX(example_id) FROM version_examples),0))')
    db.execute('CREATE INDEX IF NOT EXISTS versions_project_order ON versions(project_id,id)')
    if 'icon' not in {r['name'] for r in db.execute('PRAGMA table_info(projects)')}:
        db.execute("ALTER TABLE projects ADD COLUMN icon TEXT NOT NULL DEFAULT 'cube'")
    if 'deleted_at' not in {r['name'] for r in db.execute('PRAGMA table_info(projects)')}:
        db.execute('ALTER TABLE projects ADD COLUMN deleted_at TEXT')
    if 'group_id' not in {r['name'] for r in db.execute('PRAGMA table_info(projects)')}:
        db.execute('ALTER TABLE projects ADD COLUMN group_id INTEGER REFERENCES project_groups(id)')
    if 'deleted_at' not in {r['name'] for r in db.execute('PRAGMA table_info(runs)')}:
        db.execute('ALTER TABLE runs ADD COLUMN deleted_at TEXT')
    if 'deleted_at' not in {r['name'] for r in db.execute('PRAGMA table_info(versions)')}:
        db.execute('ALTER TABLE versions ADD COLUMN deleted_at TEXT')
    example_columns={r['name'] for r in db.execute('PRAGMA table_info(examples)')}
    if 'human_verdict' not in example_columns:
        db.execute("ALTER TABLE examples ADD COLUMN human_verdict TEXT NOT NULL DEFAULT ''")
    if 'human_reviewed_at' not in example_columns:
        db.execute('ALTER TABLE examples ADD COLUMN human_reviewed_at TEXT')
    db.execute('CREATE INDEX IF NOT EXISTS examples_review_order ON examples(project_id,human_verdict,id)')
    # Finish schema initialization before callers begin their own transactions.
    db.commit()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def require_project(db, project_id):
    row = db.execute('SELECT * FROM projects WHERE id=? AND deleted_at IS NULL', (project_id,)).fetchone()
    if row is None:
        raise LookupError('Project not found')
    return row


def next_example_id(db):
    """Keep working example IDs distinct from historical snapshot IDs."""
    db.execute('UPDATE example_counter SET value=MAX(value,(SELECT COALESCE(MAX(id),0) FROM examples))+1 WHERE id=1')
    return db.execute('SELECT value FROM example_counter WHERE id=1').fetchone()[0]


PROJECT_ICONS = frozenset({'cube', 'beaker', 'book-open', 'code-bracket', 'command-line', 'cpu-chip', 'document-text', 'globe-alt', 'light-bulb', 'sparkles', 'academic-cap', 'chat-bubble-left-right', 'circle-stack', 'heart', 'musical-note', 'paint-brush', 'rocket-launch', 'wrench-screwdriver'})


def project_icon(value):
    if not isinstance(value, str) or value not in PROJECT_ICONS:
        raise ValueError('Choose a valid project icon')
    return value


def project_data(data):
    name, description, task_type = data.get('name'), data.get('description', ''), data.get('task_type')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
        raise ValueError('Name must be between 1 and 120 characters')
    if not isinstance(description, str) or len(description) > 2000:
        raise ValueError('Description must be at most 2000 characters')
    if task_type not in ('text', 'vision'):
        raise ValueError('Choose a text or image and text task')
    return name.strip(), description.strip(), task_type


def example_data(data):
    if not isinstance(data, dict):
        raise ValueError('Each example must be an object')
    inp, out = data.get('input'), data.get('output')
    if not isinstance(inp, str) or not inp.strip() or len(inp) > 100000:
        raise ValueError('Input must be nonempty text of at most 100000 characters')
    if not isinstance(out, str) or not out.strip() or len(out) > 100000:
        raise ValueError('Output must be nonempty text of at most 100000 characters')
    origin = data.get('label_origin', 'unknown')
    review = data.get('review_state', 'unreviewed')
    group = data.get('group_key', '')
    if origin not in ('human', 'model-assisted', 'imported', 'unknown'):
        raise ValueError('Invalid label origin')
    if review not in ('unreviewed', 'reviewed', 'needs-review'):
        raise ValueError('Invalid review state')
    if not isinstance(group, str) or len(group) > 200:
        raise ValueError('Group must be text of at most 200 characters')
    return inp, out, origin, review, group.strip()


def import_examples(db, project_id, data):
    require_project(db, project_id)
    content, filename = data.get('content'), data.get('filename', 'import.jsonl')
    if not isinstance(content, str) or not content.strip():
        raise ValueError('Provide JSONL content')
    if not isinstance(filename, str) or len(filename) > 255:
        raise ValueError('Invalid filename')
    records = []
    for line_no, line in enumerate(content.splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            if not isinstance(item, dict):
                raise ValueError('Each example must be an object')
            item = dict(item)
            if 'messages' in item and not any(key in item for key in ('input', 'output', 'prompt', 'completion')):
                messages = item['messages']
                if (not isinstance(messages, list) or len(messages) != 2
                    or not all(isinstance(message, dict) for message in messages)
                    or [message.get('role') for message in messages] != ['user', 'assistant']):
                    raise ValueError('Messages must contain exactly one user turn followed by one assistant turn')
                item['input'], item['output'] = messages[0].get('content'), messages[1].get('content')
            if 'input' not in item and 'prompt' in item:
                item['input'] = item['prompt']
            if 'output' not in item and 'completion' in item:
                item['output'] = item['completion']
            for key in ('input', 'output'):
                if isinstance(item.get(key), (dict, list)):
                    item[key] = canonical(item[key])
            split = item.get('split') or data.get('split') or ''
            split = {'training':'train', 'validation':'valid', 'val':'valid'}.get(split, split)
            if split not in ('', 'train', 'valid', 'test'):
                raise ValueError('Split must be train, validation or test')
            records.append((example_data(item), split, item))
        except (ValueError, TypeError) as exc:
            raise ValueError(f'Line {line_no}: {exc}') from exc
    if not records or len(records) > 10000:
        raise ValueError('Import must contain 1 to 10000 examples')
    skip=data.get('skip_duplicates',False); preview=data.get('preview',False)
    if type(skip) is not bool or type(preview) is not bool:
        raise ValueError('Invalid duplicate-check options')
    # Compare only exact text and identical split/review/group metadata. Inputs
    # with different targets or provenance-relevant metadata remain available
    # for review, including conflicting train/validation/test assignments.
    incoming={row[0] for row,_,_ in records}
    known={}
    def source_signature(item):
        if not isinstance(item,dict): return ''
        fields={'input','output','prompt','completion','messages','split','label_origin','review_state','group_key'}
        value={key:item[key] for key in item if key not in fields}
        return canonical(value) if value else ''
    for existing in db.execute("""SELECT e.input,e.output,e.label_origin,e.review_state,e.group_key,COALESCE(s.original_split,'') AS split,s.source_record
        FROM examples e LEFT JOIN example_sources s ON s.example_id=e.id WHERE e.project_id=?""",(project_id,)):
        if existing['input'] in incoming:
            try: source=json.loads(existing['source_record']) if existing['source_record'] else {}
            except (ValueError,TypeError): source={}
            signature=(existing['output'],existing['label_origin'],existing['review_state'],existing['group_key'],existing['split'],source_signature(source))
            known.setdefault(existing['input'],set()).add(signature)
    accepted=[]; duplicates=conflicts=0
    for row,split,item in records:
        signature=(row[1],row[2],row[3],row[4],split,source_signature(item))
        previous=known.setdefault(row[0],set())
        if signature in previous:
            duplicates+=1
            if skip: continue
        elif previous:
            conflicts+=1
        previous.add(signature)
        accepted.append((row,split,item))
    result={'count':len(accepted),'total':len(records),'duplicates':duplicates,'skipped':duplicates if skip else 0,'conflicts':conflicts,'sha256':digest(content)}
    if preview:
        result['preview']=True
        return result
    if not accepted:
        result['import_id']=None
        return result
    cur=db.execute('INSERT INTO imports (project_id,filename,content,sha256) VALUES (?,?,?,?)',(project_id,filename,content,result['sha256']))
    for row,split,item in accepted:
        example=db.execute('INSERT INTO examples (id,project_id,import_id,input,output,label_origin,review_state,group_key) VALUES (?,?,?,?,?,?,?,?)',(next_example_id(db),project_id,cur.lastrowid,*row))
        if split or source_signature(item):
            provenance=item.get('provenance')
            source_id=item.get('id') or item.get('source_id') or (provenance.get('id') if isinstance(provenance,dict) else None) or example.lastrowid
            db.execute('INSERT INTO example_sources(example_id,source_id,original_split,source_record) VALUES (?,?,?,?)',(example.lastrowid,str(source_id),split,canonical(item)))
    result['import_id']=cur.lastrowid
    return result


def create_version(db, project_id, data):
    require_project(db, project_id)
    context = db.execute('SELECT split_policy FROM project_context WHERE project_id=?', (project_id,)).fetchone()
    if context and context['split_policy'] in ('preserve', 'preserve_text'):
        return create_preserved_version(db, project_id, data)
    name, seed = data.get('name'), data.get('seed', '42')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
        raise ValueError('Version name must be between 1 and 120 characters')
    if not isinstance(seed, (str, int)) or len(str(seed)) > 100:
        raise ValueError('Seed must be a short string or number')
    rows = [dict(row) for row in db.execute("SELECT e.*,s.original_split FROM examples e LEFT JOIN example_sources s ON s.example_id=e.id WHERE e.project_id=? AND e.human_verdict!='rejected' ORDER BY e.id", (project_id,))]
    if len(rows) < 3:
        raise ValueError('At least three eligible examples are needed; rejected examples are excluded')
    # Group explicit groups and exact duplicate inputs together, including transitive overlaps.
    parent = list(range(len(rows)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    seen = {}
    for i, row in enumerate(rows):
        keys = [('input', row['input'].strip())]
        if row['group_key']:
            keys.append(('group', row['group_key']))
        for key in keys:
            if key in seen:
                parent[find(i)] = find(seen[key])
            else:
                seen[key] = i
    groups = {}
    for i, row in enumerate(rows):
        groups.setdefault(find(i), []).append(row)
    if any(row['original_split'] for row in rows):
        if any(not row['original_split'] for row in rows):
            raise ValueError('All examples must have an assigned split when using imported splits')
        if any(len({row['original_split'] for row in group}) > 1 for group in groups.values()):
            raise ValueError('Duplicate inputs or groups occur in different splits')
        snapshots = []
        for row in rows:
            split = row.pop('original_split')
            snapshots.append((row['id'], split, canonical(row)))
        sha = digest(canonical(snapshots))
        cur = db.execute('INSERT INTO versions (project_id,name,seed,sha256) VALUES (?,?,?,?)', (project_id, name.strip(), 'imported splits', sha))
        db.executemany('INSERT INTO version_examples (version_id,example_id,split,snapshot) VALUES (?,?,?,?)', [(cur.lastrowid, *item) for item in snapshots])
        return cur.lastrowid
    for row in rows:
        row.pop('original_split')
    if len(groups) < 3:
        raise ValueError('At least three distinct groups are required to isolate train, validation and test')
    ordered = sorted(groups.values(), key=lambda g: digest(str(seed) + ':' + canonical(sorted(r['id'] for r in g))))
    # Reserve a whole group for each held-out set; group sizes may produce uneven proportions.
    test_count = max(1, len(ordered) // 10)
    valid_count = max(1, len(ordered) // 10)
    snapshots = []
    for i, group in enumerate(ordered):
        split = 'test' if i < test_count else 'valid' if i < test_count + valid_count else 'train'
        for row in group:
            snapshots.append((row['id'], split, canonical(row)))
    snapshots.sort()
    sha = digest(canonical(snapshots))
    cur = db.execute('INSERT INTO versions (project_id,name,seed,sha256) VALUES (?,?,?,?)', (project_id, name.strip(), str(seed), sha))
    db.executemany('INSERT INTO version_examples (version_id,example_id,split,snapshot) VALUES (?,?,?,?)', [(cur.lastrowid, *item) for item in snapshots])
    return cur.lastrowid


def create_preserved_version(db, project_id, data):
    """Snapshot reviewed working copies without moving source split assignments."""
    from .validation import cross_split_warnings, validate_label
    name = data.get('name')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
        raise ValueError('Version name must be between 1 and 120 characters')
    all_rows = [dict(row) for row in db.execute("SELECT e.*,s.original_split FROM examples e LEFT JOIN example_sources s ON s.example_id=e.id WHERE e.project_id=? AND e.human_verdict!='rejected' ORDER BY e.id", (project_id,))]
    if not all_rows:
        raise ValueError('No eligible examples are available; rejected examples are excluded')
    if any(row['original_split'] not in ('train', 'valid') for row in all_rows):
        raise ValueError('Unassigned examples must be reviewed before they can enter this frozen dataset')
    context = db.execute('SELECT output_schema,split_policy FROM project_context WHERE project_id=?', (project_id,)).fetchone()
    schema = json.loads(context['output_schema'])
    for row in all_rows:
        if context['split_policy'] == 'preserve_text':
            if not row['output'].strip():
                raise ValueError(f'Example {row["id"]} has an empty target')
            continue
        try:
            validate_label(json.loads(row['output']), schema)
        except (ValueError, TypeError, KeyError) as exc:
            raise ValueError(f'Example {row["id"]} has an invalid target: {exc}') from exc
    heldout = [dict(row) for row in db.execute('SELECT source_id,input,source_record FROM heldout_examples WHERE project_id=?', (project_id,))]
    warnings = cross_split_warnings(all_rows, heldout)
    if warnings:
        raise ValueError(f'{len(warnings)} possible cross-split duplicates require review before creating a version')
    snapshots = []
    for row in all_rows:
        split = row.pop('original_split')
        snapshots.append((row['id'], split, canonical(row)))
    sha = digest(canonical(snapshots))
    cur = db.execute('INSERT INTO versions (project_id,name,seed,sha256) VALUES (?,?,?,?)', (project_id, name.strip(), 'original assignments', sha))
    db.executemany('INSERT INTO version_examples (version_id,example_id,split,snapshot) VALUES (?,?,?,?)', [(cur.lastrowid, *item) for item in snapshots])
    return cur.lastrowid
