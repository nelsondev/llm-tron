"""Outbound device pairing for an unconfigured worker; no listener is opened."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import time
import urllib.error
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Pairing requests cannot follow redirects')


def _hash(value):
    return hashlib.sha256(value.encode('ascii')).hexdigest()


def _write_private(path, content):
    tmp = path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def ensure_credential(base, work, context, name, sleep=time.sleep):
    """Persist a worker-generated secret and wait for explicit admin approval."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    token_path = work / 'worker-token'
    pending_path = work / 'pairing-pending.json'
    if token_path.exists():
        token = token_path.read_text().strip()
        if not token: raise RuntimeError('Worker credential file is empty; inspect the existing file')
        return token
    if pending_path.exists():
        pending = json.loads(pending_path.read_text())
        if pending.get('url') != base:
            raise RuntimeError('Pending pairing belongs to a different app; inspect the worker work directory')
    else:
        pending = {'url':base, 'token':secrets.token_urlsafe(48), 'poll_secret':secrets.token_urlsafe(32)}
        _write_private(pending_path, json.dumps(pending))
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context), NoRedirect())
    def request(path, data):
        req = urllib.request.Request(base + path, data=json.dumps(data).encode(), headers={'Content-Type':'application/json'}, method='POST')
        with opener.open(req, timeout=20) as response:
            return json.load(response)
    next_notice = 0
    while True:
        try:
            if not pending.get('request_id'):
                result = request('/api/v1/worker/requests', {'name':name,'credential_hash':_hash(pending['token']),'poll_hash':_hash(pending['poll_secret'])})
                pending.update(request_id=result['request_id'], code=result['code'])
                _write_private(pending_path, json.dumps(pending))
                next_notice = 0
            if time.monotonic() >= next_notice:
                print(f"Pairing code: {pending['code']} — enter this in LLM-Tron Settings → Worker & GPU → Connect worker.", flush=True)
                next_notice = time.monotonic() + 60
            result = request('/api/v1/worker/requests/status', {'request_id':pending['request_id'],'poll_secret':pending['poll_secret']})
            if result.get('state') == 'approved':
                try:
                    fd = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                except FileExistsError:
                    if token_path.read_text().strip() != pending['token']:
                        raise RuntimeError('Another credential already exists; it was not replaced')
                else:
                    with os.fdopen(fd, 'w') as f:
                        f.write(pending['token'] + '\n'); f.flush(); os.fsync(f.fileno())
                pending_path.unlink(missing_ok=True)
                print('Worker pairing approved.', flush=True)
                return pending['token']
            if result.get('state') == 'expired':
                pending.pop('request_id', None); pending.pop('code', None)
                _write_private(pending_path, json.dumps(pending))
                print('Pairing code expired; requesting a new code.', flush=True)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                pending.pop('request_id', None); pending.pop('code', None)
                _write_private(pending_path, json.dumps(pending))
            else:
                print(f'Pairing service unavailable (HTTP {exc.code}); retrying.', flush=True)
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
            print(f'Pairing connection unavailable ({type(exc).__name__}); retrying.', flush=True)
        sleep(10)
