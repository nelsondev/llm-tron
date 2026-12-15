# LLM-Tron GPU worker

The worker connects to the app over HTTPS and handles one training or inference task at a time. It does not listen on a port or need the Docker socket. The app URL is set on the worker with `LLM_TRON_URL`; authentication uses a token file and an optional private CA file. Its persistent work directory contains cached model downloads, local job inputs and checkpoints.

## Pair a new worker

An administrator can open **Settings → Worker & GPU → Connect worker** over HTTPS to create a single-use code valid for ten minutes. From a checkout on the GPU host, run the displayed `python3 scripts/worker-auto.py pair --url https://…` command and paste the code at the prompt. The code is not placed in the command or shell history. Stop any existing worker and wait for it to show offline before redeeming the code; the app tracks only one worker. For a private CA, add `--ca-file /path/to/ca.pem`. The launcher detects the backend, creates a credential file at `~/.config/llm-tron-worker/token`, and starts a new worker using `~/.local/share/llm-tron-worker` for its work. Override these locations using `LLM_TRON_CONFIG_DIR` and `LLM_TRON_WORK_DIR`. On Linux, run as UID 1000 or root; existing directories must be owned and accessible by UID 1000. It does not overwrite a token or an existing Compose worker. Apple Silicon uses the existing native installer instead.

If the build or startup fails after pairing, the token is retained in the config directory. Inspect the error and the worker container before retrying; do not delete the credential or work directory. Set `LLM_TRON_URL`, `LLM_TRON_CONFIG_DIR`, and `LLM_TRON_WORK_DIR` to the same values and use `python3 scripts/worker-auto.py up` only if no Compose worker container was created. Otherwise inspect the existing container and use the matching Compose file to recover it. Paired credentials can be revoked by an administrator in Settings once queued and active work has finished. Revoking a credential does not rotate an existing `LLM_TRON_WORKER_TOKEN`.

## Automatic selection

On the GPU host, run `python3 scripts/worker-auto.py detect` to inspect the detected vendor and selected backend. After setting `LLM_TRON_URL`, `LLM_TRON_CONFIG_DIR` and `LLM_TRON_WORK_DIR` as described in the [deployment guide](README.md), run `python3 scripts/worker-auto.py up` to build and start a **new** worker. The launcher chooses the existing CUDA, ROCm or Intel XPU Compose file and derives device group IDs on Linux. It refuses to replace an existing Compose worker. `config` prints the selected file without displaying credentials. When multiple GPU vendors are detected, set `LLM_TRON_BACKEND=cuda`, `rocm`, or `xpu` explicitly; for multiple Intel devices, set `LLM_TRON_RENDER_DEVICE` too. The launcher requires a local Docker context because it detects devices on the machine where it runs.

On Apple Silicon macOS, `detect` selects MPS and `up` runs the existing native installer; set `LLM_TRON_URL` and `LLM_TRON_TOKEN_FILE` first. Docker on macOS does not provide this native MPS path. The installer refuses to overwrite an existing installation.

Detection identifies a vendor and selects a configuration; it does not verify GPU model support, driver compatibility, available memory, or model training compatibility. Host GPU drivers must already be installed. NVIDIA containers also need a configured NVIDIA Container Toolkit. AMD and Intel require their host devices and compatible kernel drivers. No drivers are installed or modified by the launcher. Experimental backends still require hardware validation. The existing manual configurations remain available:

- NVIDIA CUDA: `nvidia/Dockerfile.trainer` and `../deploy/compose.worker-nvidia.yaml`.
- AMD ROCm: `nvidia/Dockerfile.rocm` and `../deploy/compose.worker-rocm.yaml` (hardware validation pending).
- Intel XPU: `nvidia/Dockerfile.xpu` and `../deploy/compose.worker-intel.yaml` (hardware validation pending; the selected Intel runtime targets supported Arc-class GPUs, not UHD 630).
- Apple Silicon: `scripts/install-macos.sh` installs a native PyTorch MPS worker and launch agent (hardware validation pending). This path uses Metal through MPS; it does not use MLX.

Set `LLM_TRON_DEVICE` to `cuda`, `rocm`, `xpu`, `mps`, or `auto`. Expose only the desired GPU(s) to the container using the host runtime; the worker uses the first visible device for its jobs. `nvidia/diagnose.py` checks GPU discovery and a tiny forward/backward operation without downloading a model. Follow [the main deployment instructions](README.md) for commands and limitations.

A successful device diagnostic does not prove that a particular model, context length, or optimizer will fit or run on that GPU. The current trainer supports FP16 LoRA for compatible causal language models; QLoRA and multi-GPU training are not implemented. Apple MPS and other backends may lack individual operations used by a model; failures are reported rather than silently moving the run to a different device.
