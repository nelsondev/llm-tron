"""Outbound-only GPU worker heartbeat. It does not execute training jobs yet."""
import json
import os
import ssl
import subprocess
import time
import urllib.request
from pathlib import Path

URL = os.environ['LLM_TRON_URL'].rstrip('/')
if not URL.startswith(('http://', 'https://')):
    raise SystemExit('LLM_TRON_URL must use HTTP or HTTPS')
TOKEN = Path(os.environ['LLM_TRON_TOKEN_FILE']).read_text().strip()
if not TOKEN:
    raise SystemExit('Worker token is empty')
CONTEXT = ssl.create_default_context(cafile=os.environ['LLM_TRON_CA_FILE'])
NAME = os.environ.get('LLM_TRON_WORKER_NAME', 'nvidia-worker')


def gpu_info():
    result = subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total,memory.used,driver_version', '--format=csv,noheader,nounits'], text=True, capture_output=True, timeout=10, check=True)
    cards = []
    for row in result.stdout.splitlines():
        parts = [part.strip() for part in row.split(',')]
        if len(parts) == 4:
            cards.append({'name': parts[0], 'memory_total_mib': int(parts[1]), 'memory_used_mib': int(parts[2]), 'driver': parts[3]})
    return cards


def main():
    while True:
        try:
            payload = json.dumps({'name': NAME, 'details': {'gpus': gpu_info(), 'training_supported': False}}).encode()
            req = urllib.request.Request(URL + '/api/v1/worker/heartbeat', data=payload, headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + TOKEN}, method='POST')
            with urllib.request.urlopen(req, context=CONTEXT, timeout=15) as response:
                response.read()
            print('Worker heartbeat sent', flush=True)
        except Exception as exc:
            print(f'Worker heartbeat failed: {type(exc).__name__}: {exc}', flush=True)
        time.sleep(30)


if __name__ == '__main__':
    main()
