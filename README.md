# LLM-Tron

LLM-Tron is a self-hosted workspace for preparing datasets, fine-tuning language models with LoRA, and evaluating the results. It brings the workflow into a simple UI, from your first examples to a finished adapter.

## Features

- Create projects and import or edit JSONL examples.
- Freeze dataset versions with training, validation, and test splits.
- Register models at pinned Hugging Face revisions and create LoRA training runs.
- Compare configurations with parameter sweeps and follow worker activity.
- Inspect validation loss, evaluate outputs, and download available artifacts.
- Run the app and worker on your own infrastructure.

## Quick start

Run the published application image with Docker:

```sh
docker run -d \
  --name llm-tron \
  --restart unless-stopped \
  -p 127.0.0.1:8765:8765 \
  -e LLM_TRON_TRAINING_ENABLED=1 \
  -e LLM_TRON_SECURE_COOKIES=0 \
  -v llm-tron-data:/data \
  ghcr.io/nelsondev/llm-tron/web:v1.0
```

Open **http://127.0.0.1:8765** and create the administrator account. Your data is stored in the `llm-tron-data` Docker volume. The command above binds to this machine. For a worker on another machine, bind to a LAN-accessible address and use that address for pairing.

To train or evaluate, choose **Settings → Worker & GPU → Connect worker**. Start the published NVIDIA worker container on your GPU machine, then approve its pairing code in the app. See the [worker setup guide](docs/WORKER.md) for the Docker command and requirements.

## Container images

```text
ghcr.io/nelsondev/llm-tron/web:VERSION
ghcr.io/nelsondev/llm-tron/worker:VERSION
```

Replace `VERSION` with a published image tag such as `v1.0`. The worker image targets NVIDIA/CUDA and requires a compatible driver and NVIDIA Container Toolkit. See the [deployment guide](docs/README.md) for network access, HTTPS, storage, and backups, and the [worker guide](docs/WORKER.md) for setup and other hardware.

## Current scope

Training uses FP16 supervised LoRA with compatible Transformers causal language models. Model verification checks inference compatibility; it does not guarantee training compatibility or that a model fits in GPU memory. The app tracks one worker and runs one job at a time. QLoRA, multi-GPU training, and exact optimizer-state resume are not implemented.

Validation loss and exact-match scores are useful signals, but reviewing generated outputs remains important. Keep test examples independent of training and model selection.

## Documentation

- [Deployment guide](docs/README.md)
- [Worker guide](docs/WORKER.md)
- [Implementation guide](docs/LLM_UNDERSTANDING.md)
- [Release workflow](docs/RELEASING.md)
