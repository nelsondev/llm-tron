"""Append screened source-text examples and snapshot them without modifying prior versions."""
import json
import sys
from pathlib import Path
from .store import canonical, create_preserved_version, database, digest
from .yumtron import cross_split_warnings

VERSION_NAME='Expanded source text — screened candidates'
DESTINATIONS=((5,'Yumtron Recipe Descriptions','description'),(6,'Yumtron Recipe Step Formatting','steps'))


def extend(db,payload):
    examples=payload['examples']
    if len(examples)!=536 or payload['counts'].get('accepted')!=536: raise ValueError('Unexpected candidate count')
    seen=set()
    for x in examples:
        record=x['record']; rid=x['id']
        if rid in seen or record['id']!=rid or record['split']!='train' or record['group_id']!=rid or record['input']!=x['recipe'] or record.get('derived_label_origin')!='imported' or not x['summary'].strip() or len(x['steps'])<2 or x['steps']!=x['recipe']['instructions']:
            raise ValueError('Candidate provenance or content is invalid')
        seen.add(rid)
    out=[]
    # Preserve the original snapshot, but offer a new classification snapshot
    # without source category hints that can duplicate the answer.
    project=db.execute('SELECT name FROM projects WHERE id=4 AND deleted_at IS NULL').fetchone()
    original=db.execute('SELECT id FROM versions WHERE id=3 AND project_id=4').fetchone()
    name='Title and recipe content — no category hints'
    if not project or project['name']!='Yumtron Recipe Categorization' or not original:
        raise ValueError('Unexpected classification source snapshot')
    if db.execute('SELECT 1 FROM versions WHERE project_id=4 AND name=?',(name,)).fetchone():
        raise ValueError('Refined classification version already exists')
    rows=db.execute('SELECT example_id,split,snapshot FROM version_examples WHERE version_id=3 ORDER BY example_id').fetchall()
    if len(rows)!=904 or sum(r['split']=='train' for r in rows)!=804 or sum(r['split']=='valid' for r in rows)!=100:
        raise ValueError('Unexpected original classification split')
    snapshots=[];checked=[]
    for row in rows:
        example=json.loads(row['snapshot']);recipe=json.loads(example['input'])
        if not isinstance(recipe.get('name'),str) or not recipe['name'].strip() or not isinstance(recipe.get('ingredients'),list) or 'instructions' not in recipe:
            raise ValueError('Classification example missing title or recipe content')
        example['input']=canonical({key:recipe[key] for key in ('name','ingredients','instructions')})
        snapshots.append((row['example_id'],row['split'],canonical(example)))
        checked.append({**example,'original_split':row['split']})
    heldout=[dict(row) for row in db.execute('SELECT source_id,input,source_record FROM heldout_examples WHERE project_id=4')]
    if len(heldout)!=101 or cross_split_warnings(checked,heldout): raise ValueError('Classification split requires duplicate review')
    vid=db.execute('INSERT INTO versions(project_id,name,seed,sha256) VALUES (4,?,?,?)',(name,'original assignments',digest(canonical(snapshots)))).lastrowid
    db.executemany('INSERT INTO version_examples(version_id,example_id,split,snapshot) VALUES (?,?,?,?)',[(vid,*row) for row in snapshots])
    out.append({'project_id':4,'version_id':vid,'train':804,'valid':100,'title_present':904,'source_category_hints_removed':True})
    for pid,name,kind in DESTINATIONS:
        project=db.execute('SELECT name FROM projects WHERE id=? AND deleted_at IS NULL',(pid,)).fetchone()
        context=db.execute('SELECT split_policy FROM project_context WHERE project_id=?',(pid,)).fetchone()
        if not project or project['name']!=name or not context or context['split_policy']!='preserve_text': raise ValueError('Unexpected destination project')
        if db.execute('SELECT 1 FROM versions WHERE project_id=? AND name=?',(pid,VERSION_NAME)).fetchone(): raise ValueError('Expanded version already exists; nothing was added')
        if db.execute('SELECT count(*) FROM examples WHERE project_id=?',(pid,)).fetchone()[0]!=899: raise ValueError('Working examples changed since preparation; import stopped')
        baseline_version = 4 if pid == 5 else 5
        baseline = {row['example_id']:json.loads(row['snapshot']) for row in db.execute('SELECT example_id,snapshot FROM version_examples WHERE version_id=?',(baseline_version,))}
        current = {row['id']:dict(row) for row in db.execute('SELECT * FROM examples WHERE project_id=?',(pid,))}
        if baseline != current:
            raise ValueError('Working examples differ from the frozen baseline; review changes before expansion')
        if db.execute("SELECT 1 FROM example_sources s JOIN examples e ON e.id=s.example_id WHERE e.project_id=? AND s.source_id IN (SELECT value FROM json_each(?)) LIMIT 1",(pid,json.dumps(list(seen)))).fetchone(): raise ValueError('Candidate already exists')
        for x in examples:
            recipe=dict(x['recipe']);record=dict(x['record']);record['derivation']='Imported source-corpus English summary; machine translated; human review not established.' if kind=='description' else 'Synthetic numbered formatting target constructed from the same machine-translated source steps; not an independently rewritten pair.'
            if kind=='description': output=x['summary']
            else:
                recipe['instructions']='\n\n'.join(x['steps']);output='\n'.join(f'{i}. {step}' for i,step in enumerate(x['steps'],1))
            eid=db.execute("INSERT INTO examples(project_id,input,output,label_origin,review_state,group_key) VALUES (?,?,?,'imported','unreviewed',?)",(pid,canonical(recipe),output,x['id'])).lastrowid
            db.execute("INSERT INTO example_sources(example_id,source_id,original_split,source_record) VALUES (?,?,'train',?)",(eid,x['id'],canonical(record)))
        vid=create_preserved_version(db,pid,{'name':VERSION_NAME})
        size=db.execute("SELECT sum(length(cast(snapshot as blob))) FROM version_examples WHERE version_id=? AND split IN ('train','valid')",(vid,)).fetchone()[0]
        if size>6*1024*1024: raise ValueError('Expanded snapshot exceeds worker transfer limit')
        out.append({'project_id':pid,'version_id':vid,'added':len(examples),'train':db.execute("SELECT count(*) FROM version_examples WHERE version_id=? AND split='train'",(vid,)).fetchone()[0],'valid':db.execute("SELECT count(*) FROM version_examples WHERE version_id=? AND split='valid'",(vid,)).fetchone()[0],'bytes':size})
    return out

if __name__=='__main__':
    payload=json.load(sys.stdin)
    import os
    with database(Path(os.environ.get('LLM_TRON_DATA_DIR',str(Path.home()/'.local/share/llm-tron')))/'llm-tron.sqlite3') as db:
        db.execute('BEGIN IMMEDIATE')
        print(json.dumps(extend(db,payload)))
