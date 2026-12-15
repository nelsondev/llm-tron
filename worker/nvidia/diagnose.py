"""Check GPU discovery and an isolated forward/backward operation; no model download."""
import json
import sys
import torch
from device import device_name, gpu_cards


def main():
    backend, cards = gpu_cards()
    device = device_name()
    x = torch.ones((16, 16), device=device, dtype=torch.float32, requires_grad=True)
    loss = (x @ x).mean()
    loss.backward()
    if x.grad is None or not bool(torch.isfinite(x.grad).all().item()):
        raise RuntimeError('GPU backward check did not produce finite gradients')
    print(json.dumps({'ok': True, 'backend': backend, 'devices': cards, 'torch': torch.__version__, 'checks': ['device discovery', 'matrix multiplication', 'backward gradients']}))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}), file=sys.stderr)
        raise SystemExit(1)
