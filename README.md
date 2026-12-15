# LLM-Tron

LLM-Tron is a self-hosted workspace for preparing datasets, fine-tuning language models with LoRA, and evaluating the results. It brings the full workflow into a simple UI, from your first examples to a finished adapter.

## Features

- Create projects and import or edit JSONL examples.
- Freeze dataset versions with training, validation, and test splits.
- Register models at pinned Hugging Face revisions and create LoRA training runs.
- Compare configurations with parameter sweeps and follow worker activity.
- Inspect validation loss, evaluate outputs, and download available artifacts.
- Run the app and worker on your own infrastructure.

The application serves the UI and API from one container. A separate worker connects to it over HTTPS and runs one job at a time.

## Quick start

Start the application with Docker Compose:

```sh
git clone https://github.com/nelsondev/llm-tron.git
cd llm-tron

export LLM_TRON_WORKER_TOKEN="$(openssl rand -hex 32)"
export LLM_TRON_SECURE_COOKIES=0  # Local HTTP only
docker compose -f deploy/compose.app.yaml up -d --build
```

Open **http://127.0.0.1:8765** and create the administrator account. The app stores data in a Docker volume. Save the worker token so you can use it when connecting a worker.

To train or evaluate, connect a worker with the same token and an HTTPS address for the app. See the [deployment guide](docs/README.md) for worker setup, HTTPS, storage, and backups. Complete administrator setup before making the app accessible to others.

## Container images

Versioned images are available from [GitHub releases](https://github.com/nelsondev/llm-tron/releases):

```text
ghcr.io/nelsondev/llm-tron/web:VERSION
ghcr.io/nelsondev/llm-tron/worker:VERSION
```

The worker image targets NVIDIA/CUDA. Experimental configurations are also available for AMD ROCm, supported Intel XPU devices, and native Apple Silicon MPS. See the [worker guide](docs/WORKER.md) for requirements and setup.

## Current scope

Training uses FP16 supervised LoRA with compatible Transformers causal language models. Model verification checks inference compatibility; it does not guarantee training compatibility or that a model fits in GPU memory. The app currently tracks one worker and runs one job at a time. QLoRA, multi-GPU training, and exact optimizer-state resume are not implemented.

Validation loss and exact-match scores are useful signals, but reviewing generated outputs remains important. Keep test examples independent of training and model selection.

## Development

```sh
# From the repository root
PYTHONPATH=web python3 -m unittest discover -s web/tests

cd web/frontend
npm ci
npm test
npm run build
```

- [Deployment guide](docs/README.md)
- [Worker guide](docs/WORKER.md)
- [Implementation guide](docs/LLM_UNDERSTANDING.md)
- [Release workflow](docs/RELEASING.md)
