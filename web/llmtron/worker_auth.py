"""Pairing codes and worker credentials, stored as hashes in the control database."""
import hashlib
import hmac
import os
import secrets
import time

PAIRING_LIFETIME = 600


class WorkerOnline(Exception):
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
