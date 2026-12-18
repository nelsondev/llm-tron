"""Bounded, lease-checked, replay-safe transfer for merged model archives."""
import base64
import hashlib
import os
import re
import secrets
import shutil
import threading
import json
import stat
import zipfile
from pathlib import Path
from .store import digest

CHUNK_BYTES=1024*1024
DEFAULT_MAX=20*1024**3
_locks=[threading.Lock() for _ in range(64)]
def lock(task_id): return _locks[int(task_id)%len(_locks)]

def maximum_size():
    try: value=int(os.environ.get('LLM_TRON_MAX_EXPORT_BYTES',str(DEFAULT_MAX)))
    except ValueError: return DEFAULT_MAX
    return value if value>0 else DEFAULT_MAX

def root(data_dir):
    path=Path(data_dir)/'exports'
    if path.is_symlink(): raise ValueError('Export storage is unavailable')
    path.mkdir(mode=0o700,parents=True,exist_ok=True)
    return path

def paths(data_dir,task_id):
    base=root(data_dir)/str(int(task_id))
    return base.with_suffix('.part'),base.with_suffix('.zip')

def checked(db,task_id,lease):
    row=db.execute("SELECT id,state,lease_hash,payload FROM worker_tasks WHERE id=? AND kind='model_export'",(task_id,)).fetchone()
    if not row or not isinstance(lease,str) or not secrets.compare_digest(row['lease_hash'] or '',digest(lease)): raise ValueError('Invalid export lease')
    if row['state']!='running': raise ValueError('Export is no longer running')
    return row

def begin(db,data_dir,task_id,data):
    checked(db,task_id,data.get('lease'));size=data.get('size');sha=data.get('sha256')
    maximum=maximum_size()
    if type(size) is not int or not 0<size<=maximum or not isinstance(sha,str) or not re.fullmatch(r'[0-9a-f]{64}',sha): raise ValueError('Invalid or oversized export')
    existing=db.execute('SELECT * FROM model_exports WHERE task_id=?',(task_id,)).fetchone();part,final=paths(data_dir,task_id)
    if existing:
        if existing['size']!=size or existing['sha256']!=sha: raise ValueError('Export transfer does not match the existing upload')
        return {'offset':final.stat().st_size if existing['complete'] and final.is_file() else part.stat().st_size if part.is_file() else 0,'complete':bool(existing['complete'])}
    if shutil.disk_usage(root(data_dir)).free < size+512*1024**2: raise ValueError('Not enough free storage on the web service')
    if part.exists() or final.exists(): raise ValueError('Export storage already exists')
    with part.open('xb') as output: os.chmod(part,0o600)
    db.execute('INSERT INTO model_exports(task_id,size,sha256) VALUES (?,?,?)',(task_id,size,sha))
    return {'offset':0,'complete':False}

def chunk(db,data_dir,task_id,data):
    checked(db,task_id,data.get('lease'));row=db.execute('SELECT * FROM model_exports WHERE task_id=?',(task_id,)).fetchone()
    if not row or row['complete']: raise ValueError('Export upload is not open')
    offset=data.get('offset')
    if type(offset) is not int or offset<0 or not isinstance(data.get('content'),str) or len(data['content'])>2*CHUNK_BYTES: raise ValueError('Invalid export chunk')
    try: payload=base64.b64decode(data['content'],validate=True)
    except (ValueError,TypeError): raise ValueError('Invalid export chunk')
    if not payload or len(payload)>CHUNK_BYTES or offset+len(payload)>row['size']: raise ValueError('Invalid export chunk size')
    part,_=paths(data_dir,task_id)
    if not part.is_file() or part.is_symlink(): raise ValueError('Export upload is unavailable')
    with part.open('r+b') as output:
        length=os.fstat(output.fileno()).st_size
        if offset>length: raise ValueError('Export chunks are out of order')
        if offset<length:
            output.seek(offset)
            if output.read(len(payload))!=payload: raise ValueError('Repeated export chunk differs')
        else:
            output.seek(offset);output.write(payload);output.flush();os.fsync(output.fileno())
    return {'offset':offset+len(payload)}

def finish(db,data_dir,task_id,data):
    task=checked(db,task_id,data.get('lease'));row=db.execute('SELECT * FROM model_exports WHERE task_id=?',(task_id,)).fetchone()
    if not row: raise ValueError('Export upload is not open')
    part,final=paths(data_dir,task_id)
    if row['complete'] and final.is_file(): return {'ok':True}
    # A crash may occur after rename but before the database commit.
    candidate=final if final.is_file() and not part.exists() else part
    if not candidate.is_file() or candidate.is_symlink() or candidate.stat().st_size!=row['size']: raise ValueError('Export upload is incomplete')
    hasher=hashlib.sha256();checked_bytes=0
    with candidate.open('rb') as source:
        while True:
            block=source.read(8*1024*1024)
            if not block: break
            hasher.update(block);checked_bytes+=len(block)
            if checked_bytes>=256*1024*1024: checked(db,task_id,data.get('lease'));checked_bytes=0
    actual=hasher.hexdigest()
    if actual!=row['sha256']: raise ValueError('Export integrity check failed')
    try:
        payload=json.loads(task['payload'])
        with zipfile.ZipFile(candidate) as archive:
            entries=archive.infolist();names=[entry.filename for entry in entries]
            if not entries or len(entries)>10000 or len(set(names))!=len(names): raise ValueError('Invalid export archive entries')
            for entry in entries:
                name=entry.filename;parts=Path(name).parts
                if name.startswith('/') or '\\' in name or ':' in name or any(part in ('.','..') for part in parts) or stat.S_ISLNK(entry.external_attr >> 16) or entry.compress_type!=zipfile.ZIP_STORED or entry.flag_bits & 1: raise ValueError('Unsafe export archive entry')
            if 'config.json' not in names or 'llm-tron-manifest.json' not in names or not any(name.endswith('.safetensors') for name in names) or not any(name.startswith('tokenizer') for name in names): raise ValueError('Merged export is missing required files')
            manifest_info=archive.getinfo('llm-tron-manifest.json')
            if manifest_info.file_size>32768: raise ValueError('Invalid export manifest')
            manifest=json.loads(archive.read(manifest_info))
            expected={'format':'huggingface-transformers-safetensors','base_model':payload.get('model'),'base_revision':payload.get('revision'),'adapter_run_id':payload.get('adapter_run_id'),'adapter_attempt_id':payload.get('adapter_attempt_id')}
            if not isinstance(manifest,dict) or any(manifest.get(key)!=value for key,value in expected.items()): raise ValueError('Export manifest does not match its source')
    except (OSError,zipfile.BadZipFile,KeyError,TypeError,json.JSONDecodeError) as exc: raise ValueError('Invalid merged export archive') from exc
    db.commit();db.execute('BEGIN IMMEDIATE');checked(db,task_id,data.get('lease'))
    if candidate==part: os.replace(part,final)
    db.execute('UPDATE model_exports SET complete=1 WHERE task_id=?',(task_id,))
    return {'ok':True}
