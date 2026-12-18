"""Authenticated web gateway in front of the loopback-only control API."""
import http.client
import base64
import json
import time
from urllib.parse import urlsplit
import os
import re
import secrets
import threading
import sqlite3
import hashlib
import tempfile
import zipfile
from datetime import timedelta
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken
from flask import Flask, Response, jsonify, request, session, send_file
from flask_sock import Sock
from simple_websocket import ConnectionClosed
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager, UserMixin, current_user, login_user, logout_user
from flask_session import Session
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFError, CSRFProtect, generate_csrf
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .app import handler_for
from .store import database
from . import jobs, tasks, optimization, worker_auth
from http.server import ThreadingHTTPServer


def _secret(path):
    try:
        with path.open('xb') as f:
            os.chmod(path, 0o600)
            f.write(secrets.token_bytes(32))
    except FileExistsError:
        pass
    value = path.read_bytes()
    if len(value) < 32:
        raise RuntimeError('Invalid persistent session secret')
    return value


def create_gateway(data_dir, core_address):
    root = Path(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    app = Flask(__name__)
    app.config.update(SECRET_KEY=_secret(root / 'session-secret'),
        SQLALCHEMY_DATABASE_URI='sqlite:///' + str(root / 'auth.sqlite3'),
        SQLALCHEMY_TRACK_MODIFICATIONS=False, SESSION_TYPE='sqlalchemy',
        SESSION_COOKIE_NAME='llmtron_session', SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=os.environ.get('LLM_TRON_SECURE_COOKIES', '0') != '0',
        SESSION_COOKIE_SAMESITE='Lax', PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SESSION_CLEANUP_N_REQUESTS=100,
        WTF_CSRF_SSL_STRICT=False, MAX_CONTENT_LENGTH=24 * 1024 * 1024,
        RATELIMIT_STORAGE_URI='memory://')
    db = SQLAlchemy(app)
    app.config['SESSION_SQLALCHEMY'] = db
    Session(app)
    csrf = CSRFProtect(app)
    limiter = Limiter(get_remote_address, app=app, default_limits=[])
    sock = Sock(app)
    app.config['SOCK_SERVER_OPTIONS'] = {'max_message_size': 512 * 1024}
    updates = threading.Condition()
    update_sequence = [0]
    browser_slots = threading.BoundedSemaphore(16)
    login = LoginManager(app)
    login.session_protection = 'strong'
    passwords = PasswordHasher()
    hash_lock = threading.BoundedSemaphore(1)
    dummy_hash = passwords.hash('not-a-real-user-password')

    class User(db.Model, UserMixin):
        __tablename__ = 'accounts'
        id = db.Column(db.Integer, primary_key=True)
        username = db.Column(db.String(80), nullable=False, unique=True)
        password_hash = db.Column(db.String(512), nullable=False)
        role = db.Column(db.String(16), nullable=False, default='member')
        enabled = db.Column(db.Boolean, nullable=False, default=True)
        session_version = db.Column(db.Integer, nullable=False, default=0)
        @property
        def is_active(self): return self.enabled

    class Setting(db.Model):
        __tablename__ = 'account_settings'
        key = db.Column(db.String(64), primary_key=True)
        value = db.Column(db.String(128), nullable=False)

    class ValidatorCredential(db.Model):
        __tablename__ = 'validator_credentials'
        id = db.Column(db.Integer, primary_key=True)
        user_id = db.Column(db.Integer, db.ForeignKey('accounts.id', ondelete='CASCADE'), nullable=False)
        slot = db.Column(db.String(100), nullable=False)
        endpoint = db.Column(db.String(2000), nullable=False)
        ciphertext = db.Column(db.Text, nullable=False)
        __table_args__ = (db.UniqueConstraint('user_id','slot','endpoint'),)

    credential_cipher = Fernet(base64.urlsafe_b64encode(_secret(root / 'validator-credential-key')[:32]))

    with app.app_context():
        db.create_all()

    @login.user_loader
    def load_user(user_id):
        try:
            user = db.session.get(User, int(user_id))
            return user if user and user.enabled and session.get('auth_version') == user.session_version else None
        except (ValueError, TypeError): return None

    @app.errorhandler(CSRFError)
    def csrf_error(error): return jsonify(error='Session expired or request verification failed; refresh and retry'), 400

    @app.errorhandler(413)
    def too_large(error): return jsonify(error='Request is too large'), 413

    @app.errorhandler(429)
    def rate_limit(error): return jsonify(error='Too many attempts; please wait before trying again'), 429

    @app.after_request
    def no_cache_api(response):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'DENY')
        response.headers.setdefault('Referrer-Policy', 'same-origin')
        if request.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        elif response.status_code == 200 and re.fullmatch(r'/assets/[A-Za-z0-9_]+-[A-Za-z0-9_-]{8}\.(?:js|css)', request.path):
            response.headers['Cache-Control'] = 'private, max-age=31536000, immutable'
        return response

    def payload():
        value = request.get_json(silent=True)
        if not isinstance(value, dict): raise ValueError('A JSON object is required')
        return value

    def credentials(value):
        username, password = value.get('username'), value.get('password')
        if not isinstance(username, str) or not 3 <= len(username.strip()) <= 80 or any(not (c.isascii() and (c.isalnum() or c in '._-')) for c in username.strip()):
            raise ValueError('Username must be 3–80 letters, digits, dots, hyphens or underscores')
        validate_password(password)
        return username.strip().lower(), password

    def password_policy():
        minimum = db.session.get(Setting, 'password_min_length')
        maximum = db.session.get(Setting, 'password_max_length')
        rules = {'min_length': int(minimum.value) if minimum else 0,
                 'max_length': int(maximum.value) if maximum else 0}
        for kind in ('uppercase', 'lowercase', 'number', 'symbol'):
            setting = db.session.get(Setting, 'password_require_' + kind)
            rules['require_' + kind] = bool(setting and setting.value == '1')
        return rules

    def validate_password(password):
        if not isinstance(password, str):
            raise ValueError('Password must be text')
        rules = password_policy()
        if len(password) < rules['min_length']:
            raise ValueError(f"Password must contain at least {rules['min_length']} characters")
        if rules['max_length'] and len(password) > rules['max_length']:
            raise ValueError(f"Password must contain at most {rules['max_length']} characters")
        checks = {'uppercase': str.isupper, 'lowercase': str.islower,
                  'number': str.isdigit, 'symbol': lambda c: not c.isalnum() and not c.isspace()}
        for kind, check in checks.items():
            if rules['require_' + kind] and not any(check(c) for c in password):
                raise ValueError(f'Password must include a {kind} character')

    def user_data(user): return {'id': user.id, 'username': user.username, 'role': user.role, 'enabled': user.enabled}
    def policy():
        setting = db.session.get(Setting, 'registration_policy')
        return setting.value if setting else 'single'
    def admin(): return current_user.is_authenticated and current_user.role == 'admin'

    @app.get('/api/v1/auth/session')
    def session_info():
        return jsonify(authenticated=current_user.is_authenticated,
            user=user_data(current_user) if current_user.is_authenticated else None,
            setup_required=db.session.query(User.id).first() is None,
            registration_policy=policy(), worker_url=os.environ.get('LLM_TRON_WORKER_URL', ''), csrf_token=generate_csrf())

    @app.get('/healthz')
    def health():
        return jsonify(ok=True)

    @app.post('/api/v1/auth/setup')
    @limiter.limit('5 per minute')
    def setup():
        try:
            data = payload(); name, password = credentials(data)
            registration = data.get('registration_policy')
            if registration not in ('single', 'admin', 'open'): raise ValueError('Choose an account registration policy')
            with hash_lock: hashed = passwords.hash(password)
            db.session.execute(text('BEGIN IMMEDIATE'))
            if db.session.query(User.id).first() is not None:
                db.session.rollback(); return jsonify(error='Setup is already complete'), 409
            user = User(username=name, password_hash=hashed, role='admin')
            db.session.add_all([user, Setting(key='registration_policy', value=registration)])
            db.session.commit(); session.clear(); login_user(user, fresh=True); session['auth_version']=user.session_version; session.permanent=True; app.session_interface.regenerate(session)
            return jsonify(user=user_data(user)), 201
        except ValueError as exc:
            db.session.rollback(); return jsonify(error=str(exc)), 400

    @app.post('/api/v1/auth/login')
    @limiter.limit('10 per minute')
    def sign_in():
        data=payload(); username=data.get('username'); password=data.get('password')
        if not isinstance(username,str) or not isinstance(password,str): return jsonify(error='Invalid username or password'), 401
        user=db.session.query(User).filter_by(username=username.strip().lower()).first()
        try:
            with hash_lock: valid=passwords.verify(user.password_hash if user else dummy_hash, password)
        except (VerificationError, InvalidHashError): valid=False
        if not valid or not user or not user.enabled: return jsonify(error='Invalid username or password'), 401
        with hash_lock:
            if passwords.check_needs_rehash(user.password_hash): user.password_hash=passwords.hash(password); db.session.commit()
        session.clear(); login_user(user, fresh=True); session['auth_version']=user.session_version; session.permanent=True; app.session_interface.regenerate(session)
        return jsonify(user=user_data(user))

    @app.post('/api/v1/auth/logout')
    def sign_out():
        logout_user(); session.clear(); return jsonify(ok=True)

    @app.route('/api/v1/auth/users', methods=['GET','POST'])
    @limiter.limit('10 per minute', methods=['POST'])
    def users():
        if request.method == 'GET':
            if not admin(): return jsonify(error='Administrator access required'), 403
            return jsonify(users=[user_data(u) for u in db.session.query(User).order_by(User.id)])
        if policy() == 'single' or (policy() == 'admin' and not admin()): return jsonify(error='Account creation is not available'), 403
        try:
            data=payload(); name,password=credentials(data)
            if db.session.query(User.id).filter_by(username=name).first(): return jsonify(error='Username is unavailable'), 409
            with hash_lock: hashed=passwords.hash(password)
            user=User(username=name,password_hash=hashed,role='member'); db.session.add(user); db.session.commit()
            return jsonify(user=user_data(user)),201
        except IntegrityError:
            db.session.rollback(); return jsonify(error='Username is unavailable'),409
        except ValueError as exc: return jsonify(error=str(exc)),400

    @app.post('/api/v1/auth/password')
    @limiter.limit('10 per minute')
    def change_password():
        if not current_user.is_authenticated: return jsonify(error='Sign in required'),401
        data=payload(); old=data.get('current_password'); new=data.get('new_password')
        if not isinstance(old,str): return jsonify(error='Enter your current password'),400
        try: validate_password(new)
        except ValueError as exc: return jsonify(error=str(exc)),400
        try:
            with hash_lock: passwords.verify(current_user.password_hash,old)
        except (VerificationError,InvalidHashError): return jsonify(error='Current password is incorrect'),403
        user=current_user._get_current_object()
        with hash_lock: user.password_hash=passwords.hash(new)
        user.session_version += 1
        db.session.commit(); session.clear(); login_user(user,fresh=True); session['auth_version']=user.session_version; session.permanent=True; app.session_interface.regenerate(session)
        return jsonify(ok=True)

    @app.put('/api/v1/auth/users/<int:user_id>')
    def set_user_enabled(user_id):
        if not admin(): return jsonify(error='Administrator access required'),403
        user=db.session.get(User,user_id)
        if not user: return jsonify(error='Account not found'),404
        if user.role == 'admin': return jsonify(error='The administrator account cannot be disabled'),400
        enabled=payload().get('enabled')
        if type(enabled) is not bool: return jsonify(error='Invalid account state'),400
        user.enabled=enabled; user.session_version += 1; db.session.commit()
        return jsonify(user=user_data(user))

    @app.route('/api/v1/auth/policy', methods=['GET','PUT'])
    def registration_policy():
        if not admin(): return jsonify(error='Administrator access required'),403
        if request.method == 'PUT':
            value=payload().get('registration_policy')
            if value not in ('single','admin','open'): return jsonify(error='Invalid registration policy'),400
            setting=db.session.get(Setting,'registration_policy'); setting.value=value; db.session.commit()
        return jsonify(registration_policy=policy())

    @app.route('/api/v1/auth/password-policy', methods=['GET','PUT'])
    def configure_password_policy():
        if not admin(): return jsonify(error='Administrator access required'),403
        if request.method == 'PUT':
            data = payload()
            minimum, maximum = data.get('min_length'), data.get('max_length')
            if type(minimum) is not int or type(maximum) is not int or minimum < 0 or maximum < 0 or (maximum and maximum < minimum):
                return jsonify(error='Enter nonnegative lengths; the maximum must be zero or at least the minimum'),400
            kinds = ('uppercase', 'lowercase', 'number', 'symbol')
            if any(type(data.get('require_' + kind)) is not bool for kind in kinds):
                return jsonify(error='Choose which complexity rules to enable'),400
            if maximum and maximum < sum(data['require_' + kind] for kind in kinds):
                return jsonify(error='Maximum length is too short for the enabled complexity rules'),400
            updates = [('password_min_length',minimum),('password_max_length',maximum)]
            updates += [('password_require_' + kind, int(data['require_' + kind])) for kind in kinds]
            for key, value in updates:
                setting = db.session.get(Setting,key)
                if setting: setting.value=str(value)
                else: db.session.add(Setting(key=key,value=str(value)))
            db.session.commit()
        return jsonify(password_policy())

    def validator_credential_scope(value):
        slot=value.get('slot');endpoint=value.get('endpoint')
        if not isinstance(slot,str) or not re.fullmatch(r'(?:provider:(?:openai|gemini|claude)|project:[1-9][0-9]*:node:[A-Za-z0-9_-]{1,60})',slot):
            raise ValueError('Invalid credential scope')
        if not isinstance(endpoint,str) or len(endpoint)>2000: raise ValueError('Invalid credential endpoint')
        try: url=urlsplit(endpoint)
        except ValueError: raise ValueError('Invalid credential endpoint')
        if url.scheme not in ('http','https') or not url.hostname or url.username is not None or url.password is not None or url.fragment:
            raise ValueError('Invalid credential endpoint')
        hosts={'provider:openai':'https://api.openai.com','provider:gemini':'https://generativelanguage.googleapis.com','provider:claude':'https://api.anthropic.com'}
        if slot.startswith('provider:') and endpoint!=hosts[slot]: raise ValueError('Invalid provider endpoint')
        return slot,endpoint

    @app.route('/api/v1/auth/validator-credentials',methods=['GET','POST','PUT','DELETE'])
    def validator_credentials():
        if not current_user.is_authenticated:return jsonify(error='Sign in required'),401
        try:
            if request.method=='GET':
                return jsonify(credentials=[{'slot':row.slot,'endpoint':row.endpoint} for row in ValidatorCredential.query.filter_by(user_id=current_user.id).order_by(ValidatorCredential.slot,ValidatorCredential.endpoint)])
            data=payload();slot,endpoint=validator_credential_scope(data)
            row=ValidatorCredential.query.filter_by(user_id=current_user.id,slot=slot,endpoint=endpoint).first()
            if request.method=='POST':
                if not row:return jsonify(configured=False)
                try: token=credential_cipher.decrypt(row.ciphertext.encode('ascii')).decode('utf-8')
                except (InvalidToken,UnicodeError):return jsonify(error='This saved key cannot be decrypted. Remove it and save it again.'),409
                return jsonify(configured=True,token=token)
            if request.method=='DELETE':
                if row:db.session.delete(row);db.session.commit()
                return jsonify(ok=True)
            token=data.get('token')
            if not isinstance(token,str) or not 1<=len(token)<=4096 or not re.fullmatch(r'[\x21-\x7e]+',token):raise ValueError('Enter a token without spaces or control characters')
            encrypted=credential_cipher.encrypt(token.encode('utf-8')).decode('ascii')
            if row:row.ciphertext=encrypted
            else:db.session.add(ValidatorCredential(user_id=current_user.id,slot=slot,endpoint=endpoint,ciphertext=encrypted))
            db.session.commit();return jsonify(ok=True)
        except ValueError as exc:return jsonify(error=str(exc)),400

    def proxy():
        conn=http.client.HTTPConnection(core_address[0], core_address[1], timeout=900 if request.path.endswith('/export/finish') else 90)
        try:
            headers={key:value for key,value in request.headers if key.lower() in ('authorization','content-type','accept')}
            conn.request(request.method, request.full_path.rstrip('?'), body=request.get_data(), headers=headers)
            upstream=conn.getresponse(); content=upstream.read()
            response=Response(content,status=upstream.status)
            for key in ('Content-Type','Content-Disposition','X-Content-Type-Options'):
                if upstream.getheader(key): response.headers[key]=upstream.getheader(key)
            return response
        finally: conn.close()

    @app.post('/api/v1/worker/requests')
    @csrf.exempt
    @limiter.limit('10 per minute')
    def create_worker_request():
        data = request.get_json(silent=True)
        if not isinstance(data, dict): return jsonify(error='A JSON object is required'), 400
        try:
            with database(root / 'llm-tron.sqlite3') as conn:
                result = worker_auth.create_device_request(conn, data.get('name'), data.get('credential_hash'), data.get('poll_hash'))
        except ValueError as exc: return jsonify(error=str(exc)), 400
        return jsonify(result), 201

    @app.post('/api/v1/worker/requests/status')
    @csrf.exempt
    @limiter.limit('30 per minute')
    def worker_request_status():
        data = request.get_json(silent=True)
        if not isinstance(data, dict): return jsonify(error='A JSON object is required'), 400
        with database(root / 'llm-tron.sqlite3') as conn:
            state = worker_auth.device_request_status(conn, data.get('request_id'), data.get('poll_secret'))
        if state == 'invalid': return jsonify(error='Pairing request not found'), 404
        return jsonify(state=state)

    @app.post('/api/v1/settings/worker-requests/lookup')
    @limiter.limit('10 per minute')
    def lookup_worker_request():
        if not admin(): return jsonify(error='Administrator access required'), 403
        with database(root / 'llm-tron.sqlite3') as conn:
            row = worker_auth.device_request_by_code(conn, payload().get('code'))
        if not row or row['approved_at'] is not None: return jsonify(error='Code is invalid, expired, or already used'), 404
        return jsonify(name=row['name'], expires_at=row['expires_at'])

    @app.post('/api/v1/settings/worker-requests/approve')
    @limiter.limit('10 per minute')
    def approve_worker_request():
        if not admin(): return jsonify(error='Administrator access required'), 403
        try:
            with database(root / 'llm-tron.sqlite3') as conn:
                approved = worker_auth.approve_device_request(conn, payload().get('code'))
        except worker_auth.WorkerOnline:
            return jsonify(error='An existing worker is online. Stop it and wait until it is offline before approving another.'), 409
        except worker_auth.WorkerBusy:
            return jsonify(error='Wait for active or recovering work to reach a terminal state before approving another worker.'), 409
        if not approved: return jsonify(error='Code is invalid, expired, or already used'), 404
        return jsonify(ok=True)

    @app.post('/api/v1/settings/worker-pairing')
    @limiter.limit('10 per minute')
    def create_worker_pairing():
        if not admin(): return jsonify(error='Administrator access required'), 403
        with database(root / 'llm-tron.sqlite3') as conn:
            code, expires = worker_auth.create_pairing(conn)
        return jsonify(code=code, expires_at=expires), 201

    @app.get('/api/v1/settings/worker-credentials')
    def list_worker_credentials():
        if not admin(): return jsonify(error='Administrator access required'), 403
        with database(root / 'llm-tron.sqlite3') as conn:
            worker_auth.install(conn)
            rows = conn.execute('SELECT substr(token_hash,1,16) AS id, created_at FROM worker_credentials WHERE revoked_at IS NULL ORDER BY created_at DESC').fetchall()
        return jsonify(credentials=[dict(row) for row in rows])

    @app.delete('/api/v1/settings/worker-credentials/<credential_id>')
    def revoke_worker_credential(credential_id):
        if not admin(): return jsonify(error='Administrator access required'), 403
        if not re.fullmatch(r'[0-9a-f]{16}', credential_id): return jsonify(error='Invalid credential'), 400
        with database(root / 'llm-tron.sqlite3') as conn:
            worker_auth.install(conn); jobs.install(conn); tasks.install(conn); conn.commit()
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute("SELECT 1 FROM runs WHERE status IN ('queued','preparing','running','cancelling') LIMIT 1").fetchone() or conn.execute("SELECT 1 FROM worker_tasks WHERE state IN ('queued','running','cancelling') LIMIT 1").fetchone():
                return jsonify(error='Wait until queued and active work finishes before revoking a worker credential'), 409
            rows = conn.execute('SELECT token_hash FROM worker_credentials WHERE substr(token_hash,1,16)=? AND revoked_at IS NULL', (credential_id,)).fetchall()
            if len(rows) != 1: return jsonify(error='Credential not found'), 404
            conn.execute('UPDATE worker_credentials SET revoked_at=unixepoch() WHERE token_hash=?', (rows[0]['token_hash'],))
        return jsonify(ok=True)

    @app.post('/api/v1/worker/pair')
    @csrf.exempt
    @limiter.limit('10 per minute')
    def pair_worker():
        data = request.get_json(silent=True)
        code = data.get('code') if isinstance(data, dict) else None
        try:
            with database(root / 'llm-tron.sqlite3') as conn:
                token = worker_auth.redeem_pairing(conn, code)
        except worker_auth.WorkerOnline:
            return jsonify(error='An existing worker is online. Stop it and wait until it is offline before pairing another.'), 409
        if token is None: return jsonify(error='Pairing code is invalid, expired, or already used'), 403
        return jsonify(token=token), 201

    @sock.route('/api/v1/worker/stream')
    def worker_stream(ws):
        authorization = request.headers.get('Authorization', '')
        with database(root / 'llm-tron.sqlite3') as conn:
            if not worker_auth.authorized(conn, authorization):
                ws.close(message='Unauthorized')
                return
        while True:
            try:
                raw = ws.receive(timeout=45)
                if raw is None:
                    return
                message = json.loads(raw)
                path = message.get('path') if isinstance(message, dict) else None
                value = message.get('body') if isinstance(message, dict) else None
                chat_fragment=(isinstance(path,str) and re.fullmatch(r'/api/v1/worker/tasks/[0-9]+/update',path) and isinstance(value,dict) and value.get('state')=='running' and isinstance(value.get('progress'),dict) and value['progress'].get('event')=='chat_stream')
                if not isinstance(path, str) or not (path == '/api/v1/worker/heartbeat' or re.fullmatch(r'/api/v1/worker/jobs/[0-9]+/(?:event|status)', path) or chat_fragment) or not isinstance(value, dict):
                    ws.send(json.dumps({'status': 400, 'body': {'error': 'Invalid stream request'}}))
                    continue
                # Check every message, including after a credential is revoked.
                with database(root / 'llm-tron.sqlite3') as conn:
                    if not worker_auth.authorized(conn, authorization):
                        ws.send(json.dumps({'status': 401, 'body': {'error': 'Unauthorized'}}))
                        return
                conn = http.client.HTTPConnection(core_address[0], core_address[1], timeout=30)
                try:
                    conn.request('POST', path, body=json.dumps(value), headers={'Authorization': authorization, 'Content-Type': 'application/json'})
                    response = conn.getresponse()
                    content = json.loads(response.read())
                    status = response.status
                finally:
                    conn.close()
                ws.send(json.dumps({'status': status, 'body': content}))
                if status == 200 and not path.endswith('/status'):
                    with updates:
                        update_sequence[0] += 1
                        updates.notify_all()
            except (ConnectionClosed, TimeoutError, OSError, ValueError):
                return

    @sock.route('/api/v1/live')
    def live_stream(ws):
        # Cookies alone do not prevent cross-site WebSocket hijacking.
        origin = request.headers.get('Origin', '')
        if not current_user.is_authenticated or urlsplit(origin).netloc.lower() != request.host.lower():
            ws.close(message='Unauthorized')
            return
        if not browser_slots.acquire(blocking=False):
            ws.close(message='Too many connections')
            return
        try:
            deadline = time.monotonic() + 60
            last = -1
            while time.monotonic() < deadline:
                with updates:
                    if last == update_sequence[0]:
                        updates.wait(timeout=5)
                    current = update_sequence[0]
                ws.send(json.dumps({'type': 'changed' if current != last else 'keepalive'}))
                last = current
        except (ConnectionClosed, OSError):
            pass
        finally:
            browser_slots.release()

    @sock.route('/api/v1/projects/<int:project_id>/tasks/<int:task_id>/stream')
    def chat_stream(ws,project_id,task_id):
        origin=request.headers.get('Origin','')
        if not current_user.is_authenticated or urlsplit(origin).netloc.lower()!=request.host.lower():
            ws.close(message='Unauthorized');return
        if not browser_slots.acquire(blocking=False):
            ws.close(message='Too many connections');return
        conn=None
        try:
            conn=sqlite3.connect(f'file:{root / "llm-tron.sqlite3"}?mode=ro',uri=True,timeout=5,isolation_level=None)
            deadline=time.monotonic()+60;last=-1;previous=None
            while time.monotonic()<deadline:
                with updates:
                    if last==update_sequence[0]: updates.wait(timeout=5)
                    last=update_sequence[0]
                row=conn.execute("""SELECT t.state,c.stream_seq,c.output FROM worker_tasks t
                    JOIN projects p ON p.id=t.project_id AND p.deleted_at IS NULL
                    JOIN chat_turns c ON c.task_id=t.id
                    WHERE t.id=? AND t.project_id=? AND t.kind='playground' AND t.deleted_at IS NULL""",(task_id,project_id)).fetchone()
                if not row: ws.close(message='Chat request unavailable');return
                state,sequence,output=row;current=(state,sequence,output)
                if current!=previous:
                    ws.send(json.dumps({'type':'chat','state':state,'seq':sequence,'output':output},ensure_ascii=False));previous=current
                if state in ('completed','failed','cancelled','interrupted'):return
        except (ConnectionClosed,OSError,sqlite3.Error):
            return
        finally:
            if conn: conn.close()
            browser_slots.release()

    @app.get('/api/v1/projects/<int:project_id>/runs/<int:run_id>/adapter.zip')
    def download_adapter(project_id,run_id):
        if not current_user.is_authenticated: return jsonify(error='Sign in required'),401
        with database(root / 'llm-tron.sqlite3') as conn:
            jobs.install(conn)
            run=conn.execute("""SELECT r.name,r.base_model,r.config FROM runs r JOIN projects p ON p.id=r.project_id
                WHERE r.id=? AND r.project_id=? AND r.status='completed' AND r.deleted_at IS NULL AND p.deleted_at IS NULL""",(run_id,project_id)).fetchone()
            if not run: return jsonify(error='Run not found'),404
            attempt=conn.execute("SELECT id FROM job_attempts WHERE run_id=? AND state='completed' ORDER BY id DESC LIMIT 1",(run_id,)).fetchone()
            if not attempt: return jsonify(error='Adapter is unavailable'),404
            files=conn.execute("SELECT name,size,sha256 FROM job_artifacts WHERE attempt_id=? AND name IN ('adapter/adapter_config.json','adapter/adapter_model.safetensors')",(attempt['id'],)).fetchall()
            if len(files)!=2: return jsonify(error='Adapter is unavailable'),404
            try: revision=json.loads(run['config']).get('model_revision')
            except (TypeError,ValueError,AttributeError): revision=None
            artifact_root=root/'artifacts';folder=artifact_root/str(attempt['id'])/'adapter'
            if artifact_root.is_symlink() or folder.is_symlink() or (artifact_root/str(attempt['id'])).is_symlink(): return jsonify(error='Adapter is unavailable'),404
            archive=tempfile.TemporaryFile(dir=root)
            try:
                with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_STORED,allowZip64=True) as bundle:
                    for record in files:
                        path=artifact_root/str(attempt['id'])/record['name']
                        if path.is_symlink() or not path.is_file() or path.stat().st_size!=record['size']: raise ValueError('Adapter is unavailable')
                        hasher=hashlib.sha256()
                        with path.open('rb') as source,bundle.open(Path(record['name']).name,'w',force_zip64=True) as target:
                            while True:
                                block=source.read(1024*1024)
                                if not block: break
                                hasher.update(block);target.write(block)
                        if hasher.hexdigest()!=record['sha256']: raise ValueError('Adapter integrity check failed')
                    bundle.writestr('llm-tron-manifest.json',json.dumps({'base_model':run['base_model'],'base_revision':revision,'run_id':run_id,'attempt_id':attempt['id']},indent=2))
                archive.seek(0)
            except (OSError,ValueError,zipfile.BadZipFile) as exc:
                archive.close();return jsonify(error=str(exc)),400
        response=send_file(archive,as_attachment=True,download_name=f'llm-tron-adapter-{run_id}.zip',mimetype='application/zip',conditional=False)
        response.call_on_close(archive.close);response.headers['Cache-Control']='no-store';return response

    @app.get('/api/v1/projects/<int:project_id>/exports/<int:task_id>/download')
    def download_model_export(project_id,task_id):
        if not current_user.is_authenticated: return jsonify(error='Sign in required'),401
        with database(root / 'llm-tron.sqlite3') as conn:
            tasks.install(conn)
            row=conn.execute("""SELECT e.size,e.sha256 FROM model_exports e JOIN worker_tasks t ON t.id=e.task_id
                JOIN projects p ON p.id=t.project_id WHERE t.id=? AND t.project_id=? AND t.kind='model_export'
                AND t.state='completed' AND t.deleted_at IS NULL AND p.deleted_at IS NULL AND e.complete=1""",(task_id,project_id)).fetchone()
            if not row: return jsonify(error='Export not found'),404
            directory=root/'exports';target=directory/(str(task_id)+'.zip')
            if directory.is_symlink() or target.is_symlink() or not target.is_file() or target.stat().st_size!=row['size']:
                return jsonify(error='Export file is unavailable'),404
        response=send_file(target,as_attachment=True,download_name=f'llm-tron-merged-{task_id}.zip',mimetype='application/zip',conditional=True,etag=row['sha256'])
        response.headers['Cache-Control']='no-store'
        return response

    @app.route('/api/v1/worker/<path:subpath>', methods=['GET','POST','PUT','DELETE'])
    @csrf.exempt
    def worker_proxy(subpath):
        response=proxy()
        # Chat text stays in the authenticated task API; the shared socket only
        # signals that clients should refresh their own authorized state.
        if request.method=='POST' and response.status_code==200 and re.fullmatch(r'tasks/\d+/update',subpath):
            with updates:
                update_sequence[0] += 1
                updates.notify_all()
        return response

    @app.route('/api/v1/<path:subpath>', methods=['GET','POST','PUT','DELETE'])
    def api_proxy(subpath):
        if not current_user.is_authenticated: return jsonify(error='Sign in required'),401
        if request.path == '/api/v1/settings/gpu' and request.method != 'GET' and not admin():
            return jsonify(error='Administrator access required'),403
        return proxy()

    @app.route('/', defaults={'path':''}, methods=['GET'])
    @app.route('/<path:path>', methods=['GET'])
    def static_proxy(path): return proxy()

    return app


def main():
    from gunicorn.app.base import BaseApplication

    class Server(BaseApplication):
        def load_config(self):
            self.cfg.set('bind', f"{os.environ.get('LLM_TRON_HOST', '127.0.0.1')}:{int(os.environ.get('LLM_TRON_PORT', '8765'))}")
            self.cfg.set('workers', 1)
            self.cfg.set('worker_class', 'gthread')
            self.cfg.set('threads', 32)
            self.cfg.set('timeout', 90)

        def load(self):
            os.umask(0o077)
            root = Path(os.environ.get('LLM_TRON_DATA_DIR', Path.home() / '.local/share/llm-tron'))
            with database(root / 'llm-tron.sqlite3') as db:
                jobs.install(db); tasks.install(db); optimization.install(db)
            core = ThreadingHTTPServer(('127.0.0.1', 0), handler_for(root / 'llm-tron.sqlite3'))
            threading.Thread(target=core.serve_forever, daemon=True).start()
            return create_gateway(root, core.server_address)

    Server().run()


if __name__ == '__main__': main()
