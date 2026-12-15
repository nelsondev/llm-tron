"""Read-only Mac worker discovery. No model is loaded and no process is stopped."""
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys


def output(command):
    result = subprocess.run(command, capture_output=True, text=True, timeout=15, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def discover():
    system = platform.system()
    disk = shutil.disk_usage(os.path.expanduser('~'))
    result = {'system': system, 'machine': platform.machine(), 'python': sys.version.split()[0],
              'disk_free_bytes': disk.free, 'packages': {}, 'training_safe_to_start': False,
              'active_ml_processes': [], 'notes': []}
    for package in ('mlx', 'mlx-lm', 'mlx-vlm'):
        try:
            result['packages'][package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            result['packages'][package] = None
    if system != 'Darwin' or platform.machine() != 'arm64':
        result['notes'].append('MLX training requires a verified Apple Silicon macOS worker.')
        return result
    result['macos'] = platform.mac_ver()[0]
    memory = output(['sysctl', '-n', 'hw.memsize'])
    result['memory_bytes'] = int(memory) if memory and memory.isdecimal() else None
    pressure = output(['memory_pressure'])
    result['memory_pressure_summary'] = pressure.splitlines()[-1] if pressure else None
    processes = output(['ps', '-axo', 'pid=,command='])
    if processes is None:
        result['notes'].append('Could not inspect running processes; do not start a training job.')
        return result
    for line in processes.splitlines():
        lowered = line.lower()
        if any(marker in lowered for marker in ('mlx_vlm.server', 'mlx_vlm.train', 'mlx_lm.lora', 'mlx_lm lora', 'ollama runner')):
            # Do not expose paths, arguments, or private model names.
            result['active_ml_processes'].append({'pid': line.strip().split(None, 1)[0], 'kind': 'ML workload'})
    if result['active_ml_processes']:
        result['notes'].append('An ML workload is active. Concurrent training needs explicit resource planning.')
    if result['packages']['mlx-lm'] is None:
        result['notes'].append('mlx-lm is not installed in this Python environment.')
    # This diagnostic cannot guarantee safety and never authorizes a run.
    result['notes'].append('Discovery alone cannot establish that training is safe.')
    return result


if __name__ == '__main__':
    print(json.dumps(discover(), indent=2))
