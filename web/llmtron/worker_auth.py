"""Pairing codes and worker credentials, stored as hashes in the control database."""
import hashlib
import hmac
import os
import secrets
import time

PAIRING_LIFETIME = 600


class WorkerOnline(Exception):
    pass


class WorkerBusy(Exception):
    pass


def token_hash(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def install(db):
    db.execute('CREATE TABLE IF NOT EXISTS worker_pairing_codes (code_hash TEXT PRIMARY KEY, expires_at INTEGER NOT NULL, used_at INTEGER)')
    db.execute('CREATE TABLE IF NOT EXISTS worker_credentials (token_hash TEXT PRIMARY KEY, created_at INTEGER NOT NULL, revoked_at INTEGER)')


def create_pairing(db, now=None):
    now = int(time.time() if now is None else now)
    code = secrets.token_urlsafe(24)
    install(db)
    db.execute('BEGIN IMMEDIATE')
    db.execute('DELETE FROM worker_pairing_codes WHERE used_at IS NULL OR expires_at < ?', (now,))
    db.execute('INSERT INTO worker_pairing_codes (code_hash,expires_at) VALUES (?,?)', (token_hash(code), now + PAIRING_LIFETIME))
    return code, now + PAIRING_LIFETIME


def redeem_pairing(db, code, now=None):
    if not isinstance(code, str) or not 20 <= len(code) <= 128 or not code.isascii():
        return None
    now = int(time.time() if now is None else now)
    install(db)
    db.execute('BEGIN IMMEDIATE')
    valid = db.execute('SELECT 1 FROM worker_pairing_codes WHERE code_hash=? AND used_at IS NULL AND expires_at>?', (token_hash(code), now)).fetchone()
    if not valid:
        return None
    online = db.execute("SELECT 1 FROM worker_status WHERE id=1 AND (julianday('now') - julianday(last_seen)) * 86400 < 90").fetchone()
    if online:
        raise WorkerOnline('An existing worker is online')
    updated = db.execute('UPDATE worker_pairing_codes SET used_at=? WHERE code_hash=? AND used_at IS NULL AND expires_at>?', (now, token_hash(code), now)).rowcount
    if not updated:
        return None
    token = secrets.token_urlsafe(48)
    db.execute('INSERT INTO worker_credentials(token_hash,created_at) VALUES (?,?)', (token_hash(token), now))
    return token


def authorized(db, authorization):
    if not isinstance(authorization, str) or not authorization.isascii():
        return False
    legacy = os.environ.get('LLM_TRON_WORKER_TOKEN', '')
    if legacy and legacy.isascii() and hmac.compare_digest(authorization, 'Bearer ' + legacy):
        return True
    if not authorization.startswith('Bearer '):
        return False
    candidate = authorization[7:]
    if not candidate or not candidate.isascii() or len(candidate) > 256:
        return False
    install(db)
    return db.execute('SELECT 1 FROM worker_credentials WHERE token_hash=? AND revoked_at IS NULL', (token_hash(candidate),)).fetchone() is not None


def install_device_pairing(db):
    install(db)
    db.execute('''CREATE TABLE IF NOT EXISTS worker_pairing_requests (
        id_hash TEXT PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE,
        poll_hash TEXT NOT NULL, credential_hash TEXT NOT NULL,
        name TEXT NOT NULL, expires_at INTEGER NOT NULL, approved_at INTEGER)''')


def create_device_request(db, name, credential_hash, poll_hash, now=None):
    import re
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120 or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValueError('Invalid worker name')
    if not all(isinstance(x, str) and re.fullmatch(r'[0-9a-f]{64}', x) for x in (credential_hash, poll_hash)):
        raise ValueError('Invalid pairing request')
    now = int(time.time() if now is None else now)
    request_id = secrets.token_urlsafe(24)
    alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    code = ''.join(secrets.choice(alphabet) for _ in range(8))
    install_device_pairing(db)
    db.execute('DELETE FROM worker_pairing_requests WHERE approved_at IS NULL AND expires_at<=?', (now,))
    db.execute('INSERT INTO worker_pairing_requests(id_hash,code_hash,poll_hash,credential_hash,name,expires_at) VALUES (?,?,?,?,?,?)',
               (token_hash(request_id), token_hash(code), poll_hash, credential_hash, name.strip(), now + PAIRING_LIFETIME))
    return {'request_id':request_id, 'code':code, 'expires_at':now + PAIRING_LIFETIME}


def device_request_by_code(db, code, now=None):
    import re
    if not isinstance(code, str): return None
    code = code.strip().upper().replace('-', '')
    if not re.fullmatch(r'[A-HJ-NP-Z2-9]{8}', code): return None
    now = int(time.time() if now is None else now)
    install_device_pairing(db)
    return db.execute('SELECT name,expires_at,approved_at FROM worker_pairing_requests WHERE code_hash=? AND expires_at>?', (token_hash(code), now)).fetchone()


def approve_device_request(db, code, now=None):
    now = int(time.time() if now is None else now)
    install_device_pairing(db)
    db.execute('BEGIN IMMEDIATE')
    row = device_request_by_code(db, code, now)
    if not row or row['approved_at'] is not None: return False
    if db.execute("SELECT 1 FROM worker_status WHERE id=1 AND (julianday('now') - julianday(last_seen)) * 86400 < 90").fetchone():
        raise WorkerOnline('An existing worker is online')
    if db.execute("SELECT 1 FROM runs WHERE status IN ('preparing','running','cancelling') LIMIT 1").fetchone() or (db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='worker_tasks'").fetchone() and db.execute("SELECT 1 FROM worker_tasks WHERE state IN ('running','cancelling') LIMIT 1").fetchone()):
        raise WorkerBusy('Existing work is active or recovering')
    code = code.strip().upper().replace('-', '')
    request = db.execute('SELECT credential_hash FROM worker_pairing_requests WHERE code_hash=?', (token_hash(code),)).fetchone()
    db.execute('INSERT INTO worker_credentials(token_hash,created_at) VALUES (?,?)', (request['credential_hash'], now))
    db.execute('UPDATE worker_pairing_requests SET approved_at=? WHERE code_hash=?', (now, token_hash(code)))
    return True


def device_request_status(db, request_id, poll_secret, now=None):
    if not all(isinstance(x, str) and x.isascii() and 20 <= len(x) <= 128 for x in (request_id, poll_secret)):
        return 'invalid'
    now = int(time.time() if now is None else now)
    install_device_pairing(db)
    row = db.execute('SELECT poll_hash,expires_at,approved_at FROM worker_pairing_requests WHERE id_hash=?', (token_hash(request_id),)).fetchone()
    if not row or not hmac.compare_digest(row['poll_hash'], token_hash(poll_secret)): return 'invalid'
    if row['approved_at'] is not None: return 'approved'
    return 'expired' if row['expires_at'] <= now else 'pending'
