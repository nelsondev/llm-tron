"""Select the locally available PyTorch GPU backend without a vendor CLI."""
import os
import torch


def device_name():
    requested = os.environ.get('LLM_TRON_DEVICE', 'auto').lower()
    if requested not in ('auto', 'cuda', 'rocm', 'xpu', 'mps'):
        raise ValueError('LLM_TRON_DEVICE must be auto, cuda, rocm, xpu or mps')
    available = []
    if torch.cuda.is_available():
        available.append(('rocm' if torch.version.hip else 'cuda', 'cuda'))
    if getattr(torch, 'xpu', None) and torch.xpu.is_available():
        available.append(('xpu', 'xpu'))
    if getattr(torch.backends, 'mps', None) and torch.backends.mps.is_available():
        available.append(('mps', 'mps'))
    for backend, device in available:
        if requested in ('auto', backend):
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
        return ('rocm' if device == 'cuda' and torch.version.hip else device), cards
    if device == 'mps':
        maximum = torch.mps.recommended_max_memory()
        used = torch.mps.driver_allocated_memory()
        return 'mps', [{'name': 'Apple GPU (shared memory)', 'memory_total_mib': maximum // 1048576, 'memory_used_mib': None, 'process_memory_mib': used // 1048576, 'memory_estimate': True}]


def peak_memory():
    selected = device_name()
    if selected == 'cuda':
        return torch.cuda.max_memory_allocated()
    if selected == 'xpu':
        return torch.xpu.max_memory_allocated()
    # MPS does not expose peak allocation through this API.
    return torch.mps.driver_allocated_memory()
