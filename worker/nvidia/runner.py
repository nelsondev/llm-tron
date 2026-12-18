"""Authenticated, outbound-only single-job GPU worker runner."""
import json
import hashlib
import io
import base64
import os
import queue
import re
import secrets
import shutil
import signal
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
import urllib.error
from pathlib import Path

BASE = os.environ['LLM_TRON_URL'].rstrip('/')
if not BASE.startswith(('http://', 'https://')):
    raise SystemExit('LLM_TRON_URL must use HTTP or HTTPS')
WORK = Path(os.environ.get('LLM_TRON_WORK_DIR', '/work'))
_token_file = os.environ.get('LLM_TRON_TOKEN_FILE')
TOKEN = Path(_token_file).read_text().strip() if _token_file else None
CONTEXT = ssl.create_default_context(cafile=os.environ.get('LLM_TRON_CA_FILE') or None)
ACTIVE = WORK / 'active-attempt.json'
NAME = os.environ.get('LLM_TRON_WORKER_NAME', 'gpu-worker')
WORKER_DIR = Path(__file__).resolve().parent

class ResidentChat:
    """One reusable chat process; a running task still owns the worker lease."""
    def __init__(self):
        self.process=None;self.key=None;self.last_used=0;self.presence_managed=False

    def stop(self):
        process=self.process;self.process=None;self.key=None;self.presence_managed=False
        if process and process.poll() is None:
            try: os.killpg(process.pid,signal.SIGTERM)
            except ProcessLookupError: pass
            try: process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                try: os.killpg(process.pid,signal.SIGKILL)
                except ProcessLookupError: pass
                process.wait()
        if process and process.stdin: process.stdin.close()

    def start_task(self,task,inp,out,log_path):
        payload=task['payload'];key=(payload['model'],payload['revision'],payload.get('adapter_attempt_id'))
        if self.process and (self.process.poll() is not None or self.key!=key): self.stop()
        if not self.process:
            self.process=subprocess.Popen([sys.executable,str(WORKER_DIR/'inference.py'),'--resident'],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,text=True,start_new_session=True)
            self.key=key
        self.presence_managed=bool(payload.get('presence_managed'))
        done=out.with_suffix('.done')
        self.process.stdin.write(json.dumps({'input':str(inp),'output':str(out),'log':str(log_path),'done':str(done)})+'\n')
        self.process.stdin.flush();self.last_used=time.monotonic()
        return ResidentChatTask(self,done)


class ResidentChatTask:
    def __init__(self,resident,done):
        self.resident=resident;self.process=resident.process;self.done=done;self.pid=self.process.pid;self.returncode=None

    def poll(self):
        if self.returncode is not None: return self.returncode
        if self.done.exists():
            try: self.returncode=int(self.done.read_text())
            except (OSError,ValueError): self.returncode=1
            self.resident.last_used=time.monotonic()
            return self.returncode
        if self.process.poll() is not None: self.returncode=self.process.returncode or 1
        return self.returncode

    def wait(self,timeout=None):
        deadline=None if timeout is None else time.monotonic()+timeout
        while self.poll() is None:
            if deadline is not None and time.monotonic()>=deadline: raise subprocess.TimeoutExpired('resident chat',timeout)
            time.sleep(.05)
        return self.returncode

    def terminate(self): self.resident.stop()
    def kill(self): self.resident.stop()


_stream = None
_stream_retry_at = 0


def stream_post(path, value):
    """Use a persistent connection only for replay-safe reports."""
    global _stream, _stream_retry_at
    try:
        import websocket
    except ImportError:
        return None
    if _stream is None:
        if time.monotonic() < _stream_retry_at:
            return None
        url = ('wss://' + BASE[8:] if BASE.startswith('https://') else 'ws://' + BASE[7:]) + '/api/v1/worker/stream'
        sslopt = {'cert_reqs': ssl.CERT_REQUIRED}
        if os.environ.get('LLM_TRON_CA_FILE'):
            sslopt['ca_certs'] = os.environ['LLM_TRON_CA_FILE']
        try:
            _stream = websocket.create_connection(url, header=['Authorization: Bearer ' + TOKEN], timeout=10, sslopt=sslopt, enable_multithread=True)
        except (OSError, websocket.WebSocketException):
            _stream_retry_at = time.monotonic() + 30
            return None
    try:
        _stream.send(json.dumps({'path': path, 'body': value}))
        response = json.loads(_stream.recv())
        if not isinstance(response, dict) or not isinstance(response.get('body'), dict) or type(response.get('status')) is not int:
            raise ValueError('Invalid worker stream response')
        if response['status'] != 200:
            raise urllib.error.HTTPError(BASE + path, response['status'], 'Worker stream request failed', {}, io.BytesIO(json.dumps(response['body']).encode()))
        return response['body']
    except urllib.error.HTTPError:
        raise
    except (OSError, ValueError, websocket.WebSocketException):
        try:
            _stream.close()
        except Exception:
            pass
        _stream = None
        _stream_retry_at = time.monotonic() + 30
        return None


def post(path, value):
    # Claims, state transitions, and artifacts use HTTP because they are not
    # safe to replay after an ambiguous connection failure.
    is_chat_fragment=(re.fullmatch(r'/api/v1/worker/tasks/[0-9]+/update',path) and value.get('state')=='running' and isinstance(value.get('progress'),dict) and value['progress'].get('event')=='chat_stream')
    if path == '/api/v1/worker/heartbeat' or re.fullmatch(r'/api/v1/worker/jobs/[0-9]+/(?:status|event)', path) or is_chat_fragment:
        try: result = stream_post(path, value)
        except urllib.error.HTTPError as exc:
            # A pre-streaming gateway rejects this path on the socket; its
            # existing HTTP endpoint still accepts these idempotent fragments.
            if not is_chat_fragment or exc.code!=400: raise
            result=None
        if result is not None:
            return result
    req = urllib.request.Request(BASE + path, data=json.dumps(value).encode(), headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + TOKEN}, method='POST')
    with urllib.request.urlopen(req, context=CONTEXT, timeout=900 if path.endswith('/export/finish') else 10) as response:
        return json.load(response)


def retry_post(path, value, max_elapsed=120):
    """Retry transient transport failures without abandoning the running child.

    The bounded window stays below the server's five-minute lease expiry.
    Do not use this for claims: a lost claim response cannot be safely replayed.
    """
    deadline = time.monotonic() + max_elapsed
    delay = 1
    while True:
        try:
            return post(path, value)
        except urllib.error.HTTPError as exc:
            if exc.code not in (408, 429, 500, 502, 503, 504):
                raise
            error = exc
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            error = exc
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise error
        print(f'Worker connection interrupted ({type(error).__name__}); retrying.', flush=True)
        time.sleep(min(delay, remaining))
        delay = min(delay * 2, 10)


_chat_viewers = None

def heartbeat():
    global _chat_viewers
    from device import gpu_cards
    backend, cards = gpu_cards()
    response=retry_post('/api/v1/worker/heartbeat', {'name': NAME, 'details': {'gpus': cards, 'backend': backend, 'training_supported': bool(cards), 'capabilities':['inference_tasks_v1','chat_messages_v1','chat_stream_v1','resident_chat_v1','evaluation_comparison_v1','merged_export_v1','dynamic_model_v1','advanced_training_v1','auto_training_v1','auto_sequence_v1','attention_backend_v1','adapter_regularization_v1','checkpoint_validator_v1','pause_training_v1'], 'max_seq_length':3072}})
    _chat_viewers=response.get('chat_viewers')
    cleanup_attempts(response.get('cleanup_attempts', []))
    cleanup_tasks(response.get('cleanup_tasks', []))
    return cards


def cleanup_attempts(ids):
    """Remove only explicitly queued terminal attempts, acknowledging successes."""
    if not isinstance(ids,list) or len(ids)>50:
        return
    root=WORK / 'runs'
    if root.is_symlink():
        return
    active=None
    if ACTIVE.exists():
        try: active=json.loads(ACTIVE.read_text()).get('attempt_id')
        except (OSError,ValueError,AttributeError): return
    removed=[]
    for attempt in ids:
        if type(attempt) is not int or attempt<1 or attempt==active:
            continue
        target=root / str(attempt)
        try:
            if target.is_symlink(): target.unlink()
            elif target.exists(): shutil.rmtree(target)
        except OSError:
            continue
        removed.append(attempt)
    if removed:
        try: post('/api/v1/worker/cleanup', {'attempts':removed})
        except (OSError, ValueError): pass  # Retry acknowledgement on a later heartbeat.


def cleanup_tasks(ids):
    if not isinstance(ids,list) or len(ids)>50:
        return
    root=WORK / 'tasks'
    if root.is_symlink(): return
    active=None; active_file=WORK / 'active-task.json'
    if active_file.exists():
        try: active=json.loads(active_file.read_text()).get('id')
        except (OSError,ValueError,AttributeError): return
    removed=[]
    for task in ids:
        if type(task) is not int or task<1 or task==active: continue
        target=root / str(task)
        try:
            if target.is_symlink(): target.unlink()
            elif target.exists(): shutil.rmtree(target)
        except OSError: continue
        removed.append(task)
    if removed:
        try: post('/api/v1/worker/cleanup', {'tasks':removed})
        except (OSError, ValueError): pass  # Retry acknowledgement on a later heartbeat.


def report(attempt, lease, action, **kwargs):
    if action == 'event' and 'events' not in kwargs:
        kwargs.setdefault('event_key', secrets.token_hex(16))
    return retry_post(f'/api/v1/worker/jobs/{attempt}/{action}', {'lease': lease, **kwargs})


def upload_artifacts(attempt, lease, directory, require_adapter=False, uploaded=None):
    output = directory / 'output'
    if not output.is_dir():
        if require_adapter:
            raise RuntimeError('Training did not produce an adapter')
        return
    candidates = []
    keep = None
    job_file = directory / 'job.json'
    if job_file.is_file():
        settings = json.loads(job_file.read_text()).get('settings', {})
        if settings.get('settings_version') == 2 and settings.get('checkpoint_policy') == 'best_latest':
            state_file = output / 'checkpoint-state.json'
            if state_file.is_file():
                state = json.loads(state_file.read_text())
                best, latest = state.get('best_step'), state.get('latest_step')
                if any(type(value) is not int or value < 1 for value in (best, latest)):
                    raise ValueError('Invalid checkpoint retention state')
                keep = {f'checkpoint-{best}', f'checkpoint-{latest}'}
            else:
                keep = set()
    complete_checkpoints = set()
    manifest = output / 'manifest.json'
    if manifest.is_file():
        candidates.append(manifest)
    evaluation = output / 'evaluation.json'
    if evaluation.is_file():
        candidates.append(evaluation)
    adapter_complete = False
    for folder in sorted(output.iterdir()):
        if not folder.is_dir() or not (folder.name == 'adapter' or (folder.name.startswith('checkpoint-') and folder.name[11:].isdigit())):
            continue
        if folder.name.startswith('checkpoint-') and keep is not None and folder.name not in keep:
            continue
        config = folder / 'adapter_config.json'
        weights = folder / 'adapter_model.safetensors'
        if not config.is_file() or not weights.is_file():
            continue
        try:
            from safetensors import safe_open
            with safe_open(weights, framework='pt', device='cpu') as handle:
                if not list(handle.keys()):
                    continue
        except Exception:
            # An interrupted checkpoint write is not a valid artifact.
            continue
        candidates.extend([config, weights])
        if folder.name == 'adapter':
            adapter_complete = True
        else:
            complete_checkpoints.add(folder.name)
    if require_adapter and (not adapter_complete or not manifest.is_file()):
        raise RuntimeError('Training did not produce a complete adapter and manifest')
    for path in candidates:
        name = str(path.relative_to(output))
        if uploaded is not None and name in uploaded:
            continue
        report(attempt, lease, 'artifact', name=name, content=base64.b64encode(path.read_bytes()).decode('ascii'))
        if uploaded is not None:
            uploaded.add(name)
    if keep:
        if not keep.issubset(complete_checkpoints):
            raise RuntimeError('Retained checkpoints are incomplete; nothing was pruned')
        marker = '@retained:' + ','.join(sorted(keep))
        if uploaded is None or marker not in uploaded:
            report(attempt, lease, 'prune', keep=sorted(keep))
            if uploaded is not None:
                uploaded.add(marker)


class ExportCancelled(Exception):
    pass


def export_update(task,phase,completed=None,total=None):
    progress={'phase':phase}
    if completed is not None and total is not None: progress.update(completed=completed,total=total)
    response=retry_post(f"/api/v1/worker/tasks/{task['id']}/update",{'lease':task['lease'],'state':'running','progress':progress})
    if response.get('state')=='cancelling': raise ExportCancelled()
    if response.get('state')!='running': raise RuntimeError('Export lease is no longer active')


def wait_export_call(task,phase,fn):
    """Keep the worker lease and heartbeat alive during hashing or verification."""
    done=threading.Event();cancel=threading.Event();result={}
    def work():
        try: result['value']=fn(cancel)
        except BaseException as exc: result['error']=exc
        finally: done.set()
    thread=threading.Thread(target=work,daemon=True);thread.start();cancelled=False
    while not done.wait(5):
        heartbeat()
        try: export_update(task,phase)
        except ExportCancelled: cancelled=True;cancel.set()
    if cancelled: raise ExportCancelled()
    if 'error' in result: raise result['error']
    return result.get('value')


def upload_export(task,directory,result):
    archive=directory/'merged.zip'
    if archive.is_symlink() or not archive.is_file() or Path(result.get('archive','')).resolve()!=archive.resolve(): raise ValueError('Merged export archive is unavailable')
    size=archive.stat().st_size
    def hash_file(cancel):
        hasher=hashlib.sha256()
        with archive.open('rb') as source:
            while True:
                if cancel.is_set(): raise ExportCancelled()
                block=source.read(8*1024*1024)
                if not block: break
                hasher.update(block)
        return hasher.hexdigest()
    sha=wait_export_call(task,'hashing_export',hash_file)
    endpoint=f"/api/v1/worker/tasks/{task['id']}/export"
    state=retry_post(endpoint+'/begin',{'lease':task['lease'],'size':size,'sha256':sha});offset=state['offset']
    last=time.monotonic()
    with archive.open('rb') as source:
        source.seek(offset)
        while offset<size:
            if time.monotonic()-last>=5:
                heartbeat();export_update(task,'uploading_export',offset,size);last=time.monotonic()
            block=source.read(min(1024*1024,size-offset))
            if not block: raise ValueError('Merged export changed during upload')
            response=retry_post(endpoint+'/chunk',{'lease':task['lease'],'offset':offset,'content':base64.b64encode(block).decode('ascii')})
            offset=response['offset']
    wait_export_call(task,'verifying_export',lambda cancel: retry_post(endpoint+'/finish',{'lease':task['lease']}))
    return {'manifest':result.get('manifest',{}),'size':size,'sha256':sha}


def cleanup_checkpoints(directory):
    """Remove superseded local checkpoints only after a terminal result is saved."""
    output = directory / 'output'
    state_file = output / 'checkpoint-state.json'
    job_file = directory / 'job.json'
    if not state_file.is_file() or not job_file.is_file():
        return
    settings = json.loads(job_file.read_text()).get('settings', {})
    if settings.get('settings_version') != 2 or settings.get('checkpoint_policy') != 'best_latest':
        return
    state = json.loads(state_file.read_text())
    keep = {f"checkpoint-{state['best_step']}", f"checkpoint-{state['latest_step']}"}
    for folder in output.iterdir():
        if folder.is_dir() and not folder.is_symlink() and folder.name.startswith('checkpoint-') and folder.name[11:].isdigit() and folder.name not in keep:
            shutil.rmtree(folder)


def save_active(attempt, lease, intent=None):
    temporary = ACTIVE.with_suffix('.tmp')
    temporary.write_text(json.dumps({'attempt_id': attempt, 'lease': lease, 'intent': intent}))
    temporary.chmod(0o600)
    os.replace(temporary, ACTIVE)


def recover():
    if ACTIVE.exists():
        previous = json.loads(ACTIVE.read_text())
        attempt, lease = previous['attempt_id'], previous['lease']
        state = report(attempt, lease, 'status')['state']
        if state in ('preparing', 'running', 'cancelling'):
            intended = previous.get('intent')
            final = 'cancelled' if state == 'cancelling' else intended or 'interrupted'
            if state in ('running', 'cancelling'):
                upload_artifacts(attempt, lease, WORK / 'runs' / str(attempt), require_adapter=(final == 'completed'))
            report(attempt, lease, 'update', state=final, message='Worker reconnected; exact resume is unavailable' if final == 'interrupted' else '')
            cleanup_checkpoints(WORK / 'runs' / str(attempt))
        ACTIVE.unlink()


def execute(job):
    attempt, lease = job['attempt_id'], job['lease']
    save_active(attempt, lease)
    job_dir = WORK / 'runs' / str(attempt)
    job_dir.mkdir(parents=True, exist_ok=False)
    job_file = job_dir / 'job.json'
    job_file.write_text(json.dumps({'model': job['run']['base_model'], 'revision': job.get('model_revision') or '12fd25f77366fa6b3b4b768ec3050bf629380bac', 'dataset': job['dataset'], 'system_prompt': job.get('system_prompt', ''), 'max_seq_length': job.get('max_seq_length', 512), 'evaluation_samples': job.get('evaluation_samples', 8), 'checkpoint_validation':job.get('checkpoint_validation'), 'settings': job.get('settings', {})}))
    job_file.chmod(0o600)
    report(attempt, lease, 'update', state='running')
    process = subprocess.Popen([sys.executable, str(WORKER_DIR / 'train.py'), str(job_file), str(job_dir / 'output')], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, start_new_session=True)
    lines = queue.Queue()
    output_ready = threading.Event()
    def read_output():
        for line in process.stdout:
            lines.put(line.rstrip()[:4000])
            output_ready.set()
        output_ready.set()
    reader = threading.Thread(target=read_output, daemon=True)
    reader.start()
    next_heartbeat = time.monotonic() + 25
    next_artifact_scan = time.monotonic() + 5
    uploaded = set()
    cancelling = False
    paused = False
    batch_supported = True
    try:
        def flush_lines():
            nonlocal batch_supported
            batch = []
            while len(batch) < 100:
                try:
                    line = lines.get_nowait()
                except queue.Empty:
                    break
                if line:
                    batch.append({'message':line, 'event_key':secrets.token_hex(16)})
            if not batch:
                return
            if batch_supported:
                try:
                    report(attempt, lease, 'event', events=batch)
                    return
                except urllib.error.HTTPError as exc:
                    if exc.code != 400:
                        raise
                    try:
                        error = json.loads(exc.read()).get('error')
                    except (ValueError, AttributeError):
                        raise exc
                    if error != 'Invalid event message':
                        raise
                    batch_supported = False
            for event in batch:
                report(attempt, lease, 'event', **event)

        while process.poll() is None or reader.is_alive() or not lines.empty():
            if time.monotonic() >= next_heartbeat:
                heartbeat()
                next_heartbeat = time.monotonic() + 25
            status = report(attempt, lease, 'status', paused=paused)
            state = status['state']
            if state not in ('preparing', 'running', 'cancelling'):
                raise RuntimeError(f'Job lease is no longer active ({state})')
            if state == 'cancelling':
                if paused:
                    os.killpg(process.pid, signal.SIGCONT)
                    paused = False
                cancelling = True
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                break
            desired_pause = bool(status.get('pause_requested'))
            if desired_pause != paused and process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGSTOP if desired_pause else signal.SIGCONT)
                    paused = desired_pause
                    report(attempt, lease, 'status', paused=paused)
                except ProcessLookupError:
                    pass
            flush_lines()
            if time.monotonic() >= next_artifact_scan:
                upload_artifacts(attempt, lease, job_dir, uploaded=uploaded)
                next_artifact_scan = time.monotonic() + 5
            if process.poll() is not None and not reader.is_alive() and lines.empty():
                break
            if lines.empty():
                output_ready.wait(timeout=2)
                output_ready.clear()
        code = process.wait()
        reader.join(timeout=5)
        while not lines.empty():
            flush_lines()
        if report(attempt, lease, 'status')['state'] == 'cancelling':
            cancelling = True
        final = 'cancelled' if cancelling else 'completed' if code == 0 else 'failed'
        save_active(attempt, lease, final)
        upload_artifacts(attempt, lease, job_dir, require_adapter=(final == 'completed'), uploaded=uploaded)
        report(attempt, lease, 'update', state=final, message='' if code == 0 else f'Trainer exited with code {code}')
        cleanup_checkpoints(job_dir)
        ACTIVE.unlink()
    except Exception:
        if process.poll() == 0 and (job_dir / 'output' / 'manifest.json').is_file():
            save_active(attempt, lease, 'completed')
        if process.poll() is None:
            if paused:
                os.killpg(process.pid, signal.SIGCONT)
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        raise
    finally:
        reader.join(timeout=5)
        if not reader.is_alive():
            process.stdout.close()


def main():
    global TOKEN
    WORK.mkdir(parents=True, exist_ok=True)
    os.umask(0o077)
    if TOKEN is None:
        from pairing import ensure_credential
        TOKEN = ensure_credential(BASE, WORK, CONTEXT, NAME)
    resident=ResidentChat()
    while True:
        try:
            if resident.process and (resident.process.poll() is not None or time.monotonic()-resident.last_used>=300): resident.stop()
            task_active = WORK / 'active-task.json'
            if task_active.exists():
                old=json.loads(task_active.read_text())
                try:
                    retry_post(f"/api/v1/worker/tasks/{old['id']}/update",{'lease':old['lease'],'state':'interrupted','error':'Worker restarted during task'})
                except urllib.error.HTTPError as exc:
                    if exc.code not in (403,404): raise
                if old.get('kind')=='model_export' and type(old.get('id')) is int:
                    previous=WORK/'tasks'/str(old['id'])
                    if not previous.is_symlink():
                        shutil.rmtree(previous/'merged',ignore_errors=True);shutil.rmtree(previous/'adapter',ignore_errors=True);(previous/'merged.zip').unlink(missing_ok=True)
                task_active.unlink()
            cards = heartbeat()
            if resident.process and resident.presence_managed and _chat_viewers == 0: resident.stop()
            recover()
            if not cards and resident.process: resident.stop()
            if not cards or (not resident.process and cards[0].get('memory_used_mib') is not None and cards[0]['memory_total_mib'] - cards[0]['memory_used_mib'] < 2048):
                print('Waiting for at least 2 GiB of free GPU memory', flush=True)
                time.sleep(30)
                continue
            job = post('/api/v1/worker/jobs/claim', {'capabilities':['dynamic_model_v1','advanced_training_v1','auto_training_v1','auto_sequence_v1','attention_backend_v1','adapter_regularization_v1','checkpoint_validator_v1']})['job']
            if job:
                resident.stop()
                execute(job)
            else:
                task=post('/api/v1/worker/tasks/claim',{'capabilities':['evaluation_comparison_v1','chat_messages_v1','chat_stream_v1','resident_chat_v1','merged_export_v1']})['task']
                if task:
                    if task['kind'] not in ('playground','chat_load'): resident.stop()
                    task_active.write_text(json.dumps({'id':task['id'],'lease':task['lease'],'kind':task['kind']})); task_active.chmod(0o600)
                    directory=WORK / 'tasks' / str(task['id']);directory.mkdir(parents=True,exist_ok=False)
                    payload=task['payload'];files=payload.pop('adapter_files',None)
                    if files:
                        adapter=directory / 'adapter';adapter.mkdir()
                        for filename,content in files.items():
                            if filename not in ('adapter_config.json','adapter_model.safetensors'): raise ValueError('Invalid adapter file')
                            (adapter / filename).write_bytes(base64.b64decode(content,validate=True))
                        payload['adapter_path']=str(adapter)
                    inp=directory / 'input.json';out=directory / 'result.json';inp.write_text(json.dumps(task));inp.chmod(0o600)
                    log=(directory / 'task.log').open('w')
                    if task['kind']=='chat_load' or (task['kind']=='playground' and payload.get('messages')):
                        process=resident.start_task(task,inp,out,directory/'task.log')
                    else:
                        resident.stop()
                        process=subprocess.Popen([sys.executable,str(WORKER_DIR / ('merge_export.py' if task['kind']=='model_export' else 'inference.py')),str(inp),str(out)],stdout=log,stderr=subprocess.STDOUT,text=True,start_new_session=True)
                    progress=None
                    cancelling=False
                    processed_lines=0
                    last_task_heartbeat=time.monotonic()
                    last_task_update=time.monotonic()
                    def drain_task_log():
                        nonlocal processed_lines,progress
                        lines=(directory / 'task.log').read_text(errors='replace').splitlines(keepends=True)
                        if lines and not lines[-1].endswith(('\n','\r')): lines.pop()
                        for line in lines[processed_lines:]:
                            line=line.rstrip('\r\n')
                            if line.startswith('LLM_TRON_PROGRESS '):
                                try: progress=json.loads(line[len('LLM_TRON_PROGRESS '):])
                                except ValueError: pass
                            elif line.startswith('LLM_TRON_CHAT '):
                                try: chunk=json.loads(line[len('LLM_TRON_CHAT '):])
                                except ValueError: continue
                                response=retry_post(f"/api/v1/worker/tasks/{task['id']}/update",{'lease':task['lease'],'state':'running','progress':{'event':'chat_stream','seq':chunk.get('seq'),'text':chunk.get('text')}})
                                if response.get('state')!='running': return response
                        processed_lines=len(lines)
                        return None
                    try:
                        while process.poll() is None:
                            time.sleep(.05 if task['kind']=='playground' else 1)
                            if time.monotonic()-last_task_heartbeat>=5:
                                heartbeat();last_task_heartbeat=time.monotonic()
                            response=drain_task_log()
                            if response is None and time.monotonic()-last_task_update>=1:
                                response=retry_post(f"/api/v1/worker/tasks/{task['id']}/update",{'lease':task['lease'],'state':'running','progress':progress})
                                last_task_update=time.monotonic()
                            if response is None: continue
                            if response.get('state') not in ('running', 'cancelling'):
                                raise RuntimeError(f"Task lease is no longer active ({response.get('state')})")
                            if response.get('state')=='cancelling':
                                cancelling=True
                                try: os.killpg(process.pid,signal.SIGTERM)
                                except ProcessLookupError: pass
                                try: process.wait(timeout=15)
                                except subprocess.TimeoutExpired: os.killpg(process.pid,signal.SIGKILL);process.wait()
                                break
                        if not cancelling:
                            final_response=drain_task_log()
                            if final_response and final_response.get('state')=='cancelling': cancelling=True
                        log.flush(); output='\n'.join(line for line in (directory / 'task.log').read_text(errors='replace').splitlines() if not line.startswith('LLM_TRON_CHAT '))[-3000:]
                    finally:
                        if process.poll() is None:
                            process.terminate()
                            try: process.wait(timeout=15)
                            except subprocess.TimeoutExpired: process.kill();process.wait()
                        log.close()
                    result=json.loads(out.read_text()) if process.returncode==0 and not cancelling else None
                    task_error=(output or 'Inference process exited unexpectedly') if process.returncode and not cancelling else ''
                    if isinstance(process,ResidentChatTask) and (cancelling or process.returncode): resident.stop()
                    if task['kind']=='model_export' and result is not None:
                        try: result=upload_export(task,directory,result)
                        except ExportCancelled: cancelling=True;result=None
                        except Exception as exc: task_error=f'Export failed: {type(exc).__name__}: {exc}';result=None
                    final_state='cancelled' if cancelling else 'failed' if task_error else 'completed'
                    retry_post(f"/api/v1/worker/tasks/{task['id']}/update",{'lease':task['lease'],'state':final_state,'result':result,'error':task_error})
                    if task['kind']=='model_export':
                        shutil.rmtree(directory/'merged',ignore_errors=True);shutil.rmtree(directory/'adapter',ignore_errors=True);(directory/'merged.zip').unlink(missing_ok=True)
                    task_active.unlink()
        except Exception as exc:
            resident.stop()
            print(f'Worker error: {type(exc).__name__}: {exc}', flush=True)
        time.sleep(1 if resident.process else 5)


if __name__ == '__main__':
    main()
