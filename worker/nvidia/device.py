"""Select the locally available PyTorch GPU backend without a vendor CLI."""
import os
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


def peak_memory():
    selected = device_name()
    if selected == 'cuda':
        return torch.cuda.max_memory_allocated()
    if selected == 'xpu':
        return torch.xpu.max_memory_allocated()
    raise RuntimeError(f'Unsupported device: {selected}')


def model_dtype(config, device):
    """Gemma 3 needs bfloat16 to avoid FP16 numerical overflow."""
    if getattr(config, 'model_type', '') != 'gemma3_text':
        return torch.float16
    api = torch.cuda if device == 'cuda' else getattr(torch, 'xpu', None)
    if not api or not getattr(api, 'is_bf16_supported', lambda: False)():
        raise RuntimeError('Gemma 3 requires a GPU and PyTorch backend with bfloat16 support')
    return torch.bfloat16
