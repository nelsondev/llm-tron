"""Import a locally prepared Yumtron payload as isolated working copies."""
import json
import sys
from pathlib import Path
from .store import canonical, database, digest
from .yumtron import cross_split_warnings, validate_human_label

BLOCK = ('Training is disabled for this project: the current NVIDIA preset does not preserve the original system prompt and has a 512-token limit. '
         'A compatible trainer and further duplicate review are required before training.')


def import_project(db, payload):
    if payload.get('name') != 'Yumtron Recipe Understanding':
        raise ValueError('Unexpected project name')
    existing = db.execute('SELECT id FROM projects WHERE name=?', (payload['name'],)).fetchone()
    if existing:
        raise ValueError('A project with this name already exists; import stopped without changes')
    records = payload['records']
    if tuple(len(records[x]) for x in ('train', 'valid', 'test-unlabeled')) != (804, 100, 101):
        raise ValueError('Unexpected record counts; inspect the source before importing')
    prepared = []
    heldout = []
    ids, groups = set(), {}
    for key in ('train', 'valid', 'test-unlabeled'):
        expected = 'test' if key == 'test-unlabeled' else key
        for row in records[key]:
            if row['id'] in ids or row['split'] != expected or digest(canonical(row['input'])) != row['content_hash']:
                raise ValueError('Invalid source ID, split or input hash')
            ids.add(row['id'])
            groups.setdefault(row['group_id'], set()).add(expected)
            if expected == 'test':
                if 'target' in row:
                    raise ValueError('Held-out records must not contain generated targets')
                heldout.append({'source_id': row['id'], 'input': canonical(row['input']), 'record': row})
            else:
                origin = row.get('label_provenance', {})
                if origin.get('method') != 'model-generated' or origin.get('human_reviewed') is not False:
                    raise ValueError('Unexpected label origin')
                validate_human_label(canonical(row['input']), row['target'], payload['schema'])
                prepared.append({'id': row['id'], 'original_split': expected, 'input': canonical(row['input']), 'output': canonical(row['target']), 'row': row})
    if any(len(value) != 1 for value in groups.values()):
        raise ValueError('A source group crosses splits')
    warnings = cross_split_warnings(prepared, heldout)
    if warnings:
        raise ValueError(f'{len(warnings)} possible cross-split duplicates require review before import')
    cur = db.execute('INSERT INTO projects(name,description,task_type) VALUES (?,?,?)', (payload['name'], 'Recipe type, evidence-based tags and ingredient grouping. Source labels are model-generated candidates.', 'text'))
    pid = cur.lastrowid
    db.execute('INSERT INTO project_context(project_id,details,system_prompt,output_schema,training_block_reason,split_policy) VALUES (?,?,?,?,?,?)', (pid, canonical(payload['details']), payload['prompt'], canonical(payload['schema']), BLOCK, 'preserve'))
    snapshots = []
    for item in prepared:
        row = item['row']
        cur = db.execute('INSERT INTO examples(project_id,input,output,label_origin,review_state,group_key) VALUES (?,?,?,?,?,?)', (pid, item['input'], item['output'], 'model-assisted', 'unreviewed', row['group_id']))
        eid = cur.lastrowid
        db.execute('INSERT INTO example_sources(example_id,source_id,original_split,source_record) VALUES (?,?,?,?)', (eid, row['id'], item['original_split'], canonical(row)))
        example = dict(db.execute('SELECT * FROM examples WHERE id=?', (eid,)).fetchone())
        snapshots.append((eid, item['original_split'], canonical(example)))
    for item in heldout:
        db.execute('INSERT INTO heldout_examples(project_id,source_id,input,source_record) VALUES (?,?,?,?)', (pid, item['source_id'], item['input'], canonical(item['record'])))
    vid = db.execute('INSERT INTO versions(project_id,name,seed,sha256) VALUES (?,?,?,?)', (pid, 'Original Yumtron frozen split', '20261213', digest(canonical(snapshots)))).lastrowid
    db.executemany('INSERT INTO version_examples(version_id,example_id,split,snapshot) VALUES (?,?,?,?)', [(vid, *row) for row in snapshots])
    return {'project_id': pid, 'version_id': vid, 'train': 804, 'validation': 100, 'heldout_unlabeled': 101, 'human_reviewed': 0}


def main():
    payload = json.load(sys.stdin)
    path = Path(__import__('os').environ.get('LLM_TRON_DATA_DIR', str(Path.home() / '.local/share/llm-tron'))) / 'llm-tron.sqlite3'
    with database(path) as db:
        result = import_project(db, payload)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
