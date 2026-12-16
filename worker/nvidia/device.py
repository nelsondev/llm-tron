"""Select the locally available PyTorch GPU backend without a vendor CLI."""
import os
import math
import subprocess
import tempfile
from pathlib import Path
from functools import lru_cache
import torch


def device_name():
    requested = os.environ.get('LLM_TRON_DEVICE', 'auto').lower()
    if requested not in ('auto', 'cuda', 'rocm', 'xpu'):
        raise ValueError('LLM_TRON_DEVICE must be auto, cuda, rocm or xpu')
    available = []
    if torch.cuda.is_available():
        available.append(('rocm' if torch.version.hip else 'cuda', 'cuda'))
    if getattr(torch, 'xpu', None) and torch.xpu.is_available():
        available.append(('xpu', 'xpu'))
    for backend, device in available:
        if requested in ('auto', backend):
            if backend == 'cuda':
                prepare_cuda_linker()
            return device
    raise RuntimeError(f'No compatible GPU found for LLM_TRON_DEVICE={requested}; check the runtime, driver and device access')


def gpu_cards():
    try:
        device = device_name()
    except RuntimeError:
        return 'unavailable', []
    if device in ('cuda', 'xpu'):
        api = torch.cuda if device == 'cuda' else torch.xpu
        cards = []
        for i in range(api.device_count()):
            free, total = api.mem_get_info(i)
            cards.append({'name': api.get_device_name(i), 'memory_total_mib': total // 1048576, 'memory_used_mib': (total-free) // 1048576})
        backend = 'rocm' if device == 'cuda' and torch.version.hip else device
        if backend == 'cuda':
            try:
                output = subprocess.run(['nvidia-smi','--query-gpu=name,memory.total,memory.used',
                    '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=5, check=True).stdout
                samples = []
                for row in output.splitlines():
                    name, total, used = (value.strip() for value in row.rsplit(',', 2))
                    samples.append((name, int(total), int(used)))
                for card in cards:
                    matches = [sample for sample in samples if sample[0] == card['name']]
                    if len(matches) == 1:
                        card['memory_system_total_mib'], card['memory_system_used_mib'] = matches[0][1:]
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        return backend, cards


def peak_memory():
    selected = device_name()
    if selected == 'cuda':
        return torch.cuda.max_memory_allocated()
    if selected == 'xpu':
        return torch.xpu.max_memory_allocated()
    raise RuntimeError(f'Unsupported device: {selected}')


def memory_metrics(device):
    api = torch.cuda if device == 'cuda' else torch.xpu
    metrics = {'gpu_peak_bytes':api.max_memory_allocated(), 'gpu_memory_metric':'peak'}
    try:
        metrics['gpu_allocated_bytes'] = api.memory_allocated()
        metrics['gpu_reserved_bytes'] = api.memory_reserved()
        metrics['gpu_reserved_peak_bytes'] = api.max_memory_reserved()
        stats = api.memory_stats()
        metrics['gpu_inactive_split_bytes'] = stats.get('inactive_split_bytes.all.current', 0)
    except (AttributeError, RuntimeError):
        pass
    try:
        free, total = api.mem_get_info()
        metrics.update(gpu_device_used_bytes=total-free, gpu_device_total_bytes=total)
    except (AttributeError, RuntimeError):
        pass
    return metrics


def model_dtype(config, device):
    """Gemma 3 needs bfloat16 to avoid FP16 numerical overflow."""
    if getattr(config, 'model_type', '') != 'gemma3_text':
        return torch.float16
    api = torch.cuda if device == 'cuda' else getattr(torch, 'xpu', None)
    if not api or not getattr(api, 'is_bf16_supported', lambda: False)():
        raise RuntimeError('Gemma 3 requires a GPU and PyTorch backend with bfloat16 support')
    return torch.bfloat16


@lru_cache(maxsize=1)
def prepare_cuda_linker():
    """Provide the unversioned driver link Triton needs, including on WSL."""
    try:
        output = subprocess.run(['/sbin/ldconfig', '-p'], capture_output=True, text=True, check=True).stdout
        candidates = [line.rsplit(' => ', 1)[-1].strip() for line in output.splitlines() if line.strip().startswith('libcuda.so.1 ') and ' => ' in line]
        library = next((path for path in candidates if Path(path).is_file()), None)
        if not library:
            return
        directory = Path(tempfile.gettempdir()) / f'llm-tron-cuda-{os.getuid()}'
        directory.mkdir(mode=0o700, exist_ok=True)
        link = directory / 'libcuda.so'
        if not link.is_symlink() or os.readlink(link) != library:
            link.unlink(missing_ok=True)
            link.symlink_to(library)
        paths = os.environ.get('LIBRARY_PATH', '').split(os.pathsep)
        if str(directory) not in paths:
            os.environ['LIBRARY_PATH'] = os.pathsep.join([str(directory), *filter(None, paths)])
    except (OSError, subprocess.SubprocessError):
        # PyTorch can still find the driver through the system linker paths.
        return


def release_unused_cache(device, step):
    """Release unused CUDA cache periodically under substantial memory pressure."""
    if device != 'cuda' or torch.version.hip or step % 5:
        return False
    try:
        reserved=torch.cuda.memory_reserved(); allocated=torch.cuda.memory_allocated()
        _,total=torch.cuda.mem_get_info()
        if total > 0 and reserved > total * .75 and reserved - allocated > 1024**3:
            torch.cuda.empty_cache()
            return True
    except (AttributeError, RuntimeError):
        pass
    return False


def configure_auto_cuda_memory_limit(device, enabled):
    """Bound PyTorch's CUDA caching allocator for automatic batch recovery."""
    if not enabled or device != 'cuda' or torch.version.hip:
        return None
    raw = os.environ.get('LLM_TRON_CUDA_MEMORY_FRACTION', '1.0')
    try:
        fraction = float(raw)
    except (ValueError, TypeError):
        raise ValueError('LLM_TRON_CUDA_MEMORY_FRACTION must be between 0.1 and 1.0') from None
    if not math.isfinite(fraction) or not .1 <= fraction <= 1.0:
        raise ValueError('LLM_TRON_CUDA_MEMORY_FRACTION must be between 0.1 and 1.0')
    torch.cuda.set_per_process_memory_fraction(fraction)
    return fraction
