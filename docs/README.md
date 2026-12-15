# LLM-Tron

LLM-Tron is a self-hosted interface and API for managing datasets, training LoRA adapters, and evaluating language models. The application runs as one container with persistent storage. A worker connects outbound to the app, executes one job at a time, and sends back progress and artifacts. The worker does not listen on a network port or require access to the Docker daemon.

## Portable deployment

To use the published application image with Docker Compose:

```sh
export LLM_TRON_IMAGE=ghcr.io/nelsondev/llm-tron/web:v1.0
docker compose -f deploy/compose.app.yaml pull
docker compose -f deploy/compose.app.yaml up -d --no-build
```

For local HTTP only, set `LLM_TRON_SECURE_COOKIES=0` first. For shared use, serve the application over HTTPS with secure cookies.

To build and run from source instead:

```sh
docker compose -f deploy/compose.app.yaml up -d --build
```

At first launch, open the UI, create the administrator account and choose whether registration is closed, administrator-managed, or open. Only the first account is an administrator. Change registration policy and optional password length and complexity requirements later in Settings. Password rules default to unrestricted and apply only to new or changed passwords. The UI listens on `127.0.0.1:8765` by default. Use `LLM_TRON_BIND` and `LLM_TRON_PORT` to change the host binding. Put it behind your existing HTTPS reverse proxy and give the worker an HTTPS URL reachable from its host. The app keeps projects, dataset snapshots, run records, and uploaded artifacts in the `llm-tron-data` Docker volume. Back it up before replacing it.

For the simplest worker setup, serve the app over HTTPS and choose **Settings → Worker & GPU → Connect worker** as an administrator. Clone the repository on the GPU host, run the command shown in the UI, and paste the single-use code at the prompt. Set `LLM_TRON_WORKER_IMAGE=ghcr.io/nelsondev/llm-tron/worker:v1.0` on an NVIDIA host before running the command to use the published image without building. The code expires after ten minutes; the launcher stores a new worker credential in a restricted local file and selects the worker configuration. It will not overwrite an existing credential or replace a Compose worker. Host drivers and any required container runtime still need to be installed. The Linux container worker uses UID 1000; run pairing as that user or root. For a private CA, pass `--ca-file /path/to/ca.pem` on the GPU host. Only connect one worker at a time. See [WORKER.md](WORKER.md).

For manual setup, set `LLM_TRON_WORKER_TOKEN` for the app before starting it and use the same value on the worker. If the app is already running without that variable, reconfigure it during a safe maintenance window. Existing environment-based tokens continue to work independently of pairing.

On the worker host, prepare a directory containing a file named `token` whose contents match `LLM_TRON_WORKER_TOKEN`, plus a persistent work directory writable by UID 1000. Then run:

```sh
export LLM_TRON_URL=https://your-app-host
export LLM_TRON_CONFIG_DIR=/absolute/path/to/config
export LLM_TRON_WORK_DIR=/absolute/path/to/worker-data
docker compose -f deploy/compose.worker-nvidia.yaml up -d --build
```

The NVIDIA host must have a working driver and NVIDIA Container Toolkit. Model downloads, local checkpoints, and temporary job files are stored in the worker directory. The UI in App settings shows the worker's connection status. `LLM_TRON_URL` is configured on the worker; it is the **app's** address, not a worker listener. With a private CA, place its certificate in the configuration directory and set `LLM_TRON_CA_FILE=/config/ca.pem`. Without that variable, standard system CA certificates are used. Accounts use server-side sessions, Argon2id password hashes and CSRF protection. Existing projects are a shared workspace. Cookies require HTTPS by default; for an isolated local HTTP development instance only, set `LLM_TRON_SECURE_COOKIES=0`. Back up `auth.sqlite3`, `session-secret`, the app database, and artifacts together to preserve accounts, sessions, and paired worker credentials. Paired worker credentials can be revoked in Settings when there is no queued or active work.

For AMD ROCm, `deploy/compose.worker-rocm.yaml` and `worker/nvidia/Dockerfile.rocm` provide an experimental alternative. Set `LLM_TRON_RENDER_GID` and `LLM_TRON_VIDEO_GID` to the host device group IDs, and ensure the GPU, kernel driver, and ROCm image are compatible. This path has not been tested on an AMD GPU.

For supported Intel Arc GPUs, `deploy/compose.worker-intel.yaml` builds an experimental Intel XPU worker. Set `LLM_TRON_RENDER_GID` to the render device group ID and, if needed, `LLM_TRON_RENDER_DEVICE` to its device path. Intel UHD 630 is not among the GPUs listed for the selected [Intel PyTorch image](https://hub.docker.com/r/intel/pytorch). This XPU path has not been tested on Intel hardware.

For Apple Silicon, the native `scripts/install-macos.sh` creates a Python environment and launch agent using PyTorch MPS, preserving Metal access without Docker. Set `LLM_TRON_URL` and `LLM_TRON_TOKEN_FILE` to an HTTPS app URL and a local readable file containing the same worker token; optionally set `LLM_TRON_CA_FILE` to a private CA certificate. Run `bash scripts/install-macos.sh` on the Mac. It refuses to overwrite an existing installation. This native MPS path is experimental and has not been tested on a Mac. It does not use MLX.

`LLM_TRON_DEVICE` selects `cuda`, `rocm`, `xpu`, `mps`, or `auto` (the container examples select their backend). To check a GPU without downloading a model, run `docker compose -f deploy/compose.worker-nvidia.yaml run --rm --no-deps --entrypoint python worker /worker/diagnose.py`; substitute the ROCm or Intel Compose file on those hosts. On a Mac, run `"$HOME/Library/Application Support/LLM-Tron Worker/venv/bin/python" "$HOME/Library/Application Support/LLM-Tron Worker/diagnose.py"`. The check performs a tiny GPU matrix operation and backward pass; it does not validate a specific model or guarantee that a training run fits. Avoid running it while another GPU job is sensitive to interruption.

The worker runs FP16 LoRA for compatible Transformers causal language models and chat templates; it does not train every architecture, execute remote model code, or provide QLoRA. Hardware memory, the selected model, and context length determine whether training fits. Unsupported combinations fail with a worker error. Inference verification does not guarantee training compatibility. Only one worker is tracked by the current control plane.

For the existing private lab deployment and recovery details, see [DEPLOYMENT.md](DEPLOYMENT.md). The lab Kubernetes manifest is an environment-specific example, not a portable default. Existing data and artifacts are not modified by building these images.
