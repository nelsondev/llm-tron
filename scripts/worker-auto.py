#!/usr/bin/env python3
"""Choose a worker configuration from host-visible GPU devices.

Detection is read-only; starting a worker requires the explicit `up` command.
"""
import argparse
import getpass
import json
import ssl
import urllib.error
import urllib.request
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = {'cuda': 'compose.worker-nvidia.yaml', 'rocm': 'compose.worker-rocm.yaml', 'xpu': 'compose.worker-intel.yaml'}
VENDORS = {'0x1002': 'rocm', '0x8086': 'xpu', '0x10de': 'cuda'}


def detect_gpus(drm_root=Path('/sys/class/drm'), nvidia_available=False, system=None, machine=None):
    """Return candidate backends and their render nodes; no GPU work is performed."""
    if system is None:
        system = platform.system()
    if machine is None:
        machine = platform.machine()
    if system == 'Darwin':
        return {'mps': []} if machine in ('arm64', 'aarch64') else {}
    if system != 'Linux':
        return {}
    found = {}
    for node in sorted(drm_root.glob('renderD*')):
        if not re.fullmatch(r'renderD\d+', node.name):
            continue
        try:
            vendor = (node / 'device/vendor').read_text().strip().lower()
        except OSError:
            continue
        backend = VENDORS.get(vendor)
        if backend:
            found.setdefault(backend, []).append('/dev/dri/' + node.name)
    if nvidia_available:
        found.setdefault('cuda', [])
    return found


def nvidia_present():
    if not shutil.which('nvidia-smi'):
        return False
    try:
        result = subprocess.run(['nvidia-smi', '-L'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=10, check=False)
        return result.returncode == 0 and bool(result.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        return False


def choose_backend(found, requested):
    if requested != 'auto':
        if requested not in found:
            raise ValueError(f'{requested} was requested but no matching GPU was detected on this host.')
        return requested
    if not found:
        raise ValueError('No supported GPU was detected. Install the host GPU driver and check device access, or use the manual worker instructions.')
    if len(found) > 1:
        raise ValueError('Multiple GPU vendors were detected (' + ', '.join(sorted(found)) + '). Set LLM_TRON_BACKEND to the one you want to use.')
    return next(iter(found))


def group_id(path):
    try:
        return str(Path(path).stat().st_gid)
    except OSError as exc:
        raise ValueError(f'Cannot inspect {path}. Check that the host driver is installed and the device is present.') from exc


def configure(backend, found, environ):
    env = environ.copy()
    env['LLM_TRON_DEVICE'] = backend
    if backend == 'rocm':
        if not Path('/dev/kfd').exists():
            raise ValueError('AMD GPU detected, but /dev/kfd is missing. Install a compatible ROCm host driver.')
        nodes = found.get('rocm', [])
        if not nodes:
            raise ValueError('AMD GPU detected, but no AMD render device is available.')
        gids = {group_id(node) for node in nodes}
        if len(gids) != 1:
            raise ValueError('AMD render devices use different groups. Use the manual Compose configuration to select devices and groups.')
        env['LLM_TRON_RENDER_GID'] = gids.pop()
        env['LLM_TRON_VIDEO_GID'] = group_id('/dev/kfd')
    if backend == 'xpu':
        nodes = found.get('xpu', [])
        selected = env.get('LLM_TRON_RENDER_DEVICE')
        if selected and selected not in nodes:
            raise ValueError(f'{selected} is not a detected Intel render device.')
        if not selected and len(nodes) != 1:
            raise ValueError('Multiple Intel render devices found. Set LLM_TRON_RENDER_DEVICE to the desired device.')
        selected = selected or nodes[0]
        env['LLM_TRON_RENDER_DEVICE'] = selected
        env['LLM_TRON_RENDER_GID'] = group_id(selected)
    return env


def pair_and_start(args, backend, found):
    """Redeem a one-use code locally and provision a new worker."""
    url = (args.url or os.environ.get('LLM_TRON_URL', '')).rstrip('/')
    if not url.startswith(('http://', 'https://')):
        raise ValueError('Supply the HTTP or HTTPS app URL with --url.')
    config = Path(os.environ.get('LLM_TRON_CONFIG_DIR', str(Path.home() / '.config/llm-tron-worker'))).expanduser().resolve()
    work = Path(os.environ.get('LLM_TRON_WORK_DIR', str(Path.home() / '.local/share/llm-tron-worker'))).expanduser().resolve()
    token_file = config / 'token'
    if token_file.exists():
        raise ValueError(f'{token_file} already exists; existing credentials were not replaced.')
    if backend == 'mps':
        worker_root = Path(os.environ.get('LLM_TRON_MAC_WORKER_DIR', str(Path.home() / 'Library/Application Support/LLM-Tron Worker'))).expanduser()
        plist = Path.home() / 'Library/LaunchAgents/org.llm-tron.worker.plist'
        if worker_root.exists() or plist.exists():
            raise ValueError('A native worker installation already exists; it was not changed.')
    else:
        if os.geteuid() not in (0, 1000):
            raise ValueError('The container runs as UID 1000. Run setup as that user or root so its credential can be read.')
        if not shutil.which('docker'):
            raise ValueError('Docker is not installed or not on PATH.')
        endpoint = subprocess.run(['docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'], capture_output=True, text=True, check=True).stdout.strip()
        if not endpoint.startswith(('unix://', 'npipe://')):
            raise ValueError('The Docker context is remote; setup must run on the Docker host.')
    new_config = not config.exists()
    new_work = not work.exists()
    config.mkdir(mode=0o700, parents=True, exist_ok=True)
    if backend != 'mps':
        work.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.geteuid() == 0:
            if new_config: os.chown(config, 1000, 1000)
            if new_work: os.chown(work, 1000, 1000)
        for path in (config, work):
            st = path.stat()
            if st.st_uid != 1000 or (st.st_mode & 0o700) != 0o700:
                raise ValueError(f'{path} must be accessible and owned by UID 1000; existing permissions were not changed.')
    if args.ca_file:
        ca = Path(args.ca_file).expanduser().resolve()
        if not ca.is_file(): raise ValueError('The specified CA file does not exist.')
        target = config / 'ca.pem'
        if target.exists() and ca != target:
            raise ValueError(f'{target} already exists; it was not overwritten.')
        if ca != target:
            target.write_bytes(ca.read_bytes()); target.chmod(0o644)
        context = ssl.create_default_context(cafile=str(target))
    else:
        context = ssl.create_default_context()
    env = os.environ.copy()
    env.update(LLM_TRON_URL=url, LLM_TRON_CONFIG_DIR=str(config), LLM_TRON_WORK_DIR=str(work), LLM_TRON_TOKEN_FILE=str(token_file))
    if args.ca_file: env['LLM_TRON_CA_FILE'] = str(config / 'ca.pem') if backend == 'mps' else '/config/ca.pem'
    if backend != 'mps':
        env = configure(backend, found, env)
        compose = ['docker', 'compose', '-f', str(ROOT / 'deploy' / COMPOSE[backend])]
        existing = subprocess.run(compose + ['ps', '--all', '--quiet'], env=env, check=True, capture_output=True, text=True).stdout.strip()
        if existing: raise ValueError('A worker Compose container already exists; it was not changed.')
    code = getpass.getpass('Paste the pairing code from LLM-Tron: ').strip()
    req = urllib.request.Request(url + '/api/v1/worker/pair', data=json.dumps({'code':code}).encode(), headers={'Content-Type':'application/json'}, method='POST')
    try:
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                raise ValueError('Pairing requests cannot follow redirects.')
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context), NoRedirect())
        with opener.open(req, timeout=20) as response:
            token = json.load(response)['token']
        if not isinstance(token, str) or not token.isascii() or not 32 <= len(token) <= 256:
            raise ValueError('Invalid credential response.')
    except urllib.error.HTTPError as exc:
        if exc.code == 409:
            raise ValueError('An existing worker is online. Stop it and wait until it is offline, then retry with the same code before it expires.') from exc
        raise ValueError('Pairing failed. Check the code or generate a new one.') from exc
    except (urllib.error.URLError, ValueError, KeyError) as exc:
        raise ValueError('Pairing failed. Check the app URL and certificate; generate a new code if needed.') from exc
    fd = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(token + '\n')
    if backend != 'mps' and os.geteuid() == 0: os.chown(token_file, 1000, 1000)
    print('Worker paired. Starting the selected worker; this may take a while on the first run.', flush=True)
    if backend == 'mps':
        return subprocess.call(['bash', str(ROOT / 'scripts/install-macos.sh')], env=env)
    return subprocess.call(compose + ['up', '-d', '--no-build' if env.get('LLM_TRON_WORKER_IMAGE') else '--build', '--no-recreate'], env=env)


def main():
    parser = argparse.ArgumentParser(description='Detect GPU hardware and select an LLM-Tron worker configuration.')
    parser.add_argument('command', nargs='?', choices=('detect', 'config', 'up', 'pair'), default='detect', help='detect hardware, show configuration, start a worker, or pair and start a new worker')
    parser.add_argument('--url', help='HTTP or HTTPS address of the app (for pairing)')
    parser.add_argument('--ca-file', help='host path to a private CA certificate (for pairing)')
    args = parser.parse_args()
    requested = os.environ.get('LLM_TRON_BACKEND', 'auto').lower()
    if requested not in ('auto', 'cuda', 'rocm', 'xpu', 'mps'):
        parser.error('LLM_TRON_BACKEND must be auto, cuda, rocm, xpu or mps')
    try:
        found = detect_gpus(nvidia_available=nvidia_present())
        backend = choose_backend(found, requested)
        print(f'Detected GPU vendor; selected worker backend: {backend}' + (f" ({', '.join(found[backend])})" if found[backend] else ''), flush=True)
        print('Detection does not establish that this GPU, its driver, or a particular model is supported.', flush=True)
        if args.command == 'detect':
            return 0
        if args.command == 'pair':
            return pair_and_start(args, backend, found)
        if backend == 'mps':
            if args.command == 'config':
                print('Apple Silicon uses the native installer: bash scripts/install-macos.sh')
                return 0
            print('Starting the native Apple Silicon installer.', flush=True)
            return subprocess.call(['bash', str(ROOT / 'scripts/install-macos.sh')])
        if not shutil.which('docker'):
            raise ValueError('Docker is not installed or not on PATH.')
        endpoint = subprocess.run(['docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'], capture_output=True, text=True, check=True).stdout.strip()
        if not endpoint.startswith(('unix://', 'npipe://')):
            raise ValueError('The Docker context is remote; host GPU detection must run on the Docker host.')
        env = configure(backend, found, os.environ)
        compose = ['docker', 'compose', '-f', str(ROOT / 'deploy' / COMPOSE[backend])]
        if args.command == 'config':
            # Do not print rendered environment variables, which may contain secrets.
            print(f'Compose file: deploy/{COMPOSE[backend]}')
            print('Set LLM_TRON_URL, LLM_TRON_CONFIG_DIR, and LLM_TRON_WORK_DIR before starting.')
            return 0
        for key in ('LLM_TRON_URL', 'LLM_TRON_CONFIG_DIR', 'LLM_TRON_WORK_DIR'):
            if not env.get(key):
                raise ValueError(f'Set {key} before starting the worker.')
        if not env['LLM_TRON_URL'].startswith(('http://', 'https://')):
            raise ValueError('LLM_TRON_URL must use HTTP or HTTPS.')
        existing = subprocess.run(compose + ['ps', '--all', '--quiet'], env=env, check=True, capture_output=True, text=True).stdout.strip()
        if existing:
            raise ValueError('A worker Compose container already exists. It was not started, stopped, or replaced; inspect it before making changes.')
        print('Starting a new worker; existing containers and work directories are not replaced.', flush=True)
        return subprocess.call(compose + ['up', '-d', '--no-build' if env.get('LLM_TRON_WORKER_IMAGE') else '--build', '--no-recreate'], env=env)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f'Worker setup: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
