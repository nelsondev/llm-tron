#!/bin/bash
set -euo pipefail

if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
  echo 'This installer requires Apple Silicon macOS.' >&2
  exit 1
fi
: "${LLM_TRON_URL:?Set the HTTP or HTTPS URL of your LLM-Tron app}"
: "${LLM_TRON_TOKEN_FILE:?Set the path to a file containing the worker token}"
case "$LLM_TRON_URL" in http://*|https://*) ;; *) echo 'The app URL must use HTTP or HTTPS.' >&2; exit 1;; esac
[[ -r "$LLM_TRON_TOKEN_FILE" ]] || { echo 'Worker token file is not readable.' >&2; exit 1; }
worker_root="${LLM_TRON_MAC_WORKER_DIR:-$HOME/Library/Application Support/LLM-Tron Worker}"
plist_path="$HOME/Library/LaunchAgents/org.llm-tron.worker.plist"
if [[ -e "$worker_root" || -e "$plist_path" ]]; then
  echo 'Worker directory or launch agent already exists; existing files were not changed.' >&2
  exit 1
fi
script_dir="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$worker_root" "$HOME/Library/LaunchAgents"
cp "$script_dir"/../worker/nvidia/{runner.py,train.py,inference.py,device.py,diagnose.py,pairing.py} "$worker_root/"
python3 -m venv "$worker_root/venv"
"$worker_root/venv/bin/python" -m pip install 'torch>=2.5,<3' 'transformers==4.48.3' 'peft==0.14.0' 'accelerate==1.3.0' safetensors
export LLM_TRON_MAC_WORKER_DIR="$worker_root"
export LLM_TRON_MAC_PLIST_PATH="$plist_path"
"$worker_root/venv/bin/python" - <<'PY'
import os, plistlib
from pathlib import Path
root = Path(os.environ['LLM_TRON_MAC_WORKER_DIR'])
env = {'LLM_TRON_URL': os.environ['LLM_TRON_URL'],
       'LLM_TRON_TOKEN_FILE': os.environ['LLM_TRON_TOKEN_FILE'],
       'LLM_TRON_WORK_DIR': str(root / 'work'),
       'LLM_TRON_WORKER_NAME': os.environ.get('LLM_TRON_WORKER_NAME', 'mac-worker'),
       'LLM_TRON_DEVICE': 'mps',
       'HF_HOME': str(root / 'work' / 'cache')}
if os.environ.get('LLM_TRON_CA_FILE'):
    env['LLM_TRON_CA_FILE'] = os.environ['LLM_TRON_CA_FILE']
plist = {'Label': 'org.llm-tron.worker', 'ProgramArguments': [str(root / 'venv/bin/python'), str(root / 'runner.py')],
         'EnvironmentVariables': env, 'RunAtLoad': True, 'KeepAlive': True,
         'StandardOutPath': str(root / 'worker.log'), 'StandardErrorPath': str(root / 'worker-error.log')}
with open(os.environ['LLM_TRON_MAC_PLIST_PATH'], 'xb') as f:
    plistlib.dump(plist, f)
PY
launchctl bootstrap "gui/$(id -u)" "$plist_path"
echo "Worker installed at $worker_root"
