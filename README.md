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

Start the application with Docker Compose and the published image:

```sh
git clone https://github.com/nelsondev/llm-tron.git
cd llm-tron

export LLM_TRON_IMAGE=ghcr.io/nelsondev/llm-tron/web:v1.0
export LLM_TRON_SECURE_COOKIES=0  # Local HTTP only
docker compose -f deploy/compose.app.yaml pull
docker compose -f deploy/compose.app.yaml up -d --no-build
```

Open **http://127.0.0.1:8765** and create the administrator account. The app stores data in a Docker volume.

To train or evaluate, serve the app over HTTPS and open **Settings → Worker & GPU → Connect worker** as an administrator. On the GPU machine, clone this repository, choose the published NVIDIA image, and run the command shown in the UI:

```sh
export LLM_TRON_WORKER_IMAGE=ghcr.io/nelsondev/llm-tron/worker:v1.0
# Then run the pairing command displayed in the app.
```

The launcher selects the GPU backend, asks for the single-use pairing code, and starts the worker without building the image locally. The published worker image targets NVIDIA/CUDA and requires an NVIDIA driver and Container Toolkit. Host drivers are still required. For other hardware, omit `LLM_TRON_WORKER_IMAGE` to build the selected worker configuration locally.

For HTTPS, storage, existing workers, private CAs, and alternative hardware, see the [deployment guide](docs/README.md) and [worker guide](docs/WORKER.md). Complete administrator setup before making the app accessible to others.

## Container images

```text
ghcr.io/nelsondev/llm-tron/web:VERSION
ghcr.io/nelsondev/llm-tron/worker:VERSION
```

Replace `VERSION` with a published image tag such as `v1.0`. Archives are available from [GitHub releases](https://github.com/nelsondev/llm-tron/releases). The `v1.0` container images have been updated since the original Git tag and release archives; the image's `org.opencontainers.image.revision` label identifies its source commit.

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
