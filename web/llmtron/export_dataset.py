"""Export immutable train/validation snapshots without including reserved test rows."""
import hashlib
import io
import json
import zipfile
from .store import require_project


def export_version(db, project_id, version_id):
    project=require_project(db, project_id)
    version=db.execute('SELECT * FROM versions WHERE project_id=? AND id=?',(project_id,version_id)).fetchone()
    if version is None: raise LookupError('Dataset version not found')
    size=db.execute("SELECT COALESCE(SUM(LENGTH(CAST(v.snapshot AS BLOB))+COALESCE(LENGTH(CAST(s.source_record AS BLOB)),0)),0) FROM version_examples v LEFT JOIN example_sources s ON s.example_id=v.example_id WHERE v.version_id=? AND v.split IN ('train','valid')",(version_id,)).fetchone()[0]
    if size>32*1024*1024: raise ValueError('Dataset export exceeds the 32 MiB snapshot and provenance limit')
    context=db.execute('SELECT system_prompt FROM project_context WHERE project_id=?',(project_id,)).fetchone()
    prompt=context['system_prompt'] if context else ''
    splits={'train':[],'valid':[]}
    rows=db.execute("SELECT v.split,v.snapshot,s.source_id,s.original_split,s.source_record FROM version_examples v LEFT JOIN example_sources s ON s.example_id=v.example_id WHERE v.version_id=? AND v.split IN ('train','valid') ORDER BY v.example_id",(version_id,))
    for row in rows:
        example=json.loads(row['snapshot'])
        item={key:example.get(key) for key in ('id','input','output','label_origin','review_state','group_key')}
        if row['source_id']:
            source=json.loads(row['source_record'])
            item['source']={'id':row['source_id'],'original_split':row['original_split'],'provenance':source.get('provenance'),'label_provenance':source.get('label_provenance') if source.get('derived_label_origin','model-assisted')=='model-assisted' else None,'derivation':source.get('derivation')}
        splits[row['split']].append(item)
    files={filename:''.join(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n' for row in splits[split]).encode('utf-8') for split,filename in (('train','train.jsonl'),('valid','validation.jsonl'))}
    manifest={'format_version':1,'project':{'id':project_id,'name':project['name'],'task_type':project['task_type']},'version':{'id':version_id,'name':version['name'],'sha256':version['sha256'],'created_at':version['created_at']},'counts':{k:len(v) for k,v in splits.items()},'files_sha256':{name:hashlib.sha256(content).hexdigest() for name,content in files.items()},'system_prompt':prompt,'system_prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(),'prompt_note':'This is the current project default, not a prompt pinned to this dataset version. Individual training runs may use a different prompt.','test_policy':'Test and held-out examples are not exported.'}
    readme=('LLM-Tron dataset export\n\ntrain.jsonl and validation.jsonl contain one frozen example per line. '
            'Fields input and output are the exact snapshot strings. Label origin, review state, group key, '
            'and available source provenance are retained. The current project default system prompt is in manifest.json; '
            'it is not pinned to this dataset version and may differ from a training run prompt. '
            'Test and separately held-out examples are excluded.\n')
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for filename,content in files.items(): archive.writestr(filename,content)
        archive.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
        archive.writestr('README.txt',readme)
    return output.getvalue()
