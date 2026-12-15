# LLM-Tron GPU worker

The worker connects to the app over HTTPS and handles one training or inference task at a time. It does not listen on a port or need the Docker socket. The app URL is set on the worker with `LLM_TRON_URL`; authentication uses a token file and an optional private CA file. Its persistent work directory contains cached model downloads, local job inputs and checkpoints.

- NVIDIA CUDA: `nvidia/Dockerfile.trainer` and `../deploy/compose.worker-nvidia.yaml`.
- AMD ROCm: `nvidia/Dockerfile.rocm` and `../deploy/compose.worker-rocm.yaml` (hardware validation pending).
- Intel XPU: `nvidia/Dockerfile.xpu` and `../deploy/compose.worker-intel.yaml` (hardware validation pending; the selected Intel runtime targets supported Arc-class GPUs, not UHD 630).
- Apple Silicon: `scripts/install-macos.sh` installs a native PyTorch MPS worker and launch agent (hardware validation pending). This path uses Metal through MPS; it does not use MLX.

Set `LLM_TRON_DEVICE` to `cuda`, `rocm`, `xpu`, `mps`, or `auto`. Expose only the desired GPU(s) to the container using the host runtime; the worker uses the first visible device for its jobs. `nvidia/diagnose.py` checks GPU discovery and a tiny forward/backward operation without downloading a model. Follow [the main deployment instructions](README.md) for commands and limitations.

A successful device diagnostic does not prove that a particular model, context length, or optimizer will fit or run on that GPU. The current trainer supports FP16 LoRA for compatible causal language models; QLoRA and multi-GPU training are not implemented. Apple MPS and other backends may lack individual operations used by a model; failures are reported rather than silently moving the run to a different device.
