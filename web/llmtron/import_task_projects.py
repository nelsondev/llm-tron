"""Import task-specific copies with the source's frozen train/validation/test groups."""
import json
import sys
from pathlib import Path
from .store import database,canonical,digest
from .yumtron import cross_split_warnings


def import_projects(db, payload):
    projects=payload['projects']; heldout=payload['heldout']
    expected={'category':('Yumtron Recipe Categorization',804,100), 'description':('Yumtron Recipe Descriptions',799,100), 'steps':('Yumtron Recipe Step Formatting',799,100)}
    if len(projects)!=3 or len(heldout)!=101 or {p['kind'] for p in projects}!=set(expected): raise ValueError('Unexpected task or held-out counts')
    if any(db.execute('SELECT 1 FROM projects WHERE name=?',(p['name'],)).fetchone() for p in projects): raise ValueError('A destination project already exists; no changes made')
    result=[]
    for project in projects:
        name,ntrain,nvalid=expected[project['kind']];items=project['items']
        if project['name']!=name or sum(x['split']=='train' for x in items)!=ntrain or sum(x['split']=='valid' for x in items)!=nvalid or len(items)!=ntrain+nvalid: raise ValueError('Unexpected task split counts')
        seen=set(); checked=[]
        for x in items:
            if x['source_id'] in seen or x['split'] not in ('train','valid') or x['record']['id']!=x['source_id'] or x['record']['split']!=x['split'] or x['record']['group_id']!=x['group_id'] or not x['output'].strip(): raise ValueError('Invalid source provenance')
            seen.add(x['source_id']); checked.append({'id':x['source_id'],'original_split':x['split'],'input':canonical(x['input']),'group_key':x['group_id']})
        reserved=[{'source_id':x['id'],'input':canonical(x['input']),'source_record':canonical(x)} for x in heldout]
        if cross_split_warnings(checked,reserved): raise ValueError('Possible cross-split or held-out duplicates require review')
        detail={'purpose':{'category':'Predict one recipe type as plain text. Targets are model-generated candidates, not verified labels.','description':'Write a concise recipe description. Targets are imported machine-translated source summaries, not independently human-reviewed.','steps':'Format existing cooking instructions as numbered steps. Inputs and outputs are derived from the same machine-translated source steps; these are synthetic formatting pairs, not independent rewrites.'}[project['kind']], 'warnings':['Original train and validation assignments are preserved. The separate 101 held-out recipes are excluded. Duplicate screening is heuristic, not exhaustive.','Review source provenance and labels before treating evaluation as ground truth.'], 'duplicate_flags':[], 'experiments':[], 'evaluation':'Validation uses the original frozen validation split. No independently human-reviewed test set was present at import.'}
        pid=db.execute('INSERT INTO projects(name,description,task_type) VALUES (?,?,\'text\')',(name,detail['purpose'])).lastrowid
        db.execute("INSERT INTO project_context(project_id,details,system_prompt,output_schema,training_block_reason,split_policy) VALUES (?,?,?,'{}','','preserve_text')",(pid,canonical(detail),project['prompt']))
        snapshots=[]
        for item in items:
            eid=db.execute('INSERT INTO examples(project_id,input,output,label_origin,review_state,group_key) VALUES (?,?,?,?,?,?)',(pid,canonical(item['input']),item['output'],item['origin'],'unreviewed',item['group_id'])).lastrowid
            db.execute('INSERT INTO example_sources(example_id,source_id,original_split,source_record) VALUES (?,?,?,?)',(eid,item['source_id'],item['split'],canonical(item['record'])))
            example=dict(db.execute('SELECT * FROM examples WHERE id=?',(eid,)).fetchone());snapshots.append((eid,item['split'],canonical(example)))
        for item in reserved:
            db.execute('INSERT INTO heldout_examples(project_id,source_id,input,source_record) VALUES (?,?,?,?)',(pid,item['source_id'],item['input'],item['source_record']))
        vid=db.execute('INSERT INTO versions(project_id,name,seed,sha256) VALUES (?,?,?,?)',(pid,'Original Yumtron frozen split','original assignments',digest(canonical(snapshots)))).lastrowid
        db.executemany('INSERT INTO version_examples(version_id,example_id,split,snapshot) VALUES (?,?,?,?)',[(vid,*item) for item in snapshots])
        result.append({'name':name,'project_id':pid,'version_id':vid,'train':ntrain,'valid':nvalid,'heldout':len(reserved)})
    return result

if __name__=='__main__':
    payload=json.load(sys.stdin)
    with database(Path(__import__('os').environ.get('LLM_TRON_DATA_DIR',str(Path.home()/'.local/share/llm-tron')))/'llm-tron.sqlite3') as db:
        print(json.dumps(import_projects(db,payload)))
