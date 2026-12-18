# LLM-Tron

LLM-Tron is a self-hosted workspace for preparing datasets, fine-tuning language models with LoRA, and evaluating the results. It brings the workflow into a simple UI, from your first examples to a finished adapter.

Many training interfaces are designed to run alongside the GPU doing the work. LLM-Tron separates the interface from the worker: host the app locally and connect a GPU machine wherever it is, whether that is another computer on your network or a cloud GPU VM. The worker connects outward to the app, so it does not need an inbound port.

## Features

- Create projects and import or edit JSONL examples.
- Freeze dataset versions with training, validation, and test splits.
- Register models at pinned Hugging Face revisions and create LoRA training runs.
- Tune configurations with automatic studies and follow worker activity.
- Inspect validation loss, compare outputs, chat with models, and export adapters or merged models.
- Run the app and worker on your own infrastructure.

## Quick start

### 1. Start the app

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

### 2. Connect a GPU worker

On your NVIDIA GPU machine, install Docker, a compatible NVIDIA driver, and NVIDIA Container Toolkit. Start the worker with an app address it can reach:

```sh
docker run -d \
  --name llm-tron-worker \
  --restart unless-stopped \
  --gpus all \
  -e LLM_TRON_URL=http://192.168.1.10:8765 \
  -v llm-tron-worker:/work \
  ghcr.io/nelsondev/llm-tron/worker:v1.0
```

Replace the example address with your app host's address. If the worker runs on another machine, make sure the app's port is bound to an address the worker can reach. A cloud worker also needs a network route to your app. HTTP traffic is unencrypted, so use a trusted network; HTTPS is supported too.

Find the worker's pairing code:

```sh
docker logs llm-tron-worker
```

In the app, open **Settings → Worker & GPU → Connect worker**, enter the code, check the worker name, and approve it. The worker connects automatically and keeps its credential in the `llm-tron-worker` volume. The pairing dialog also provides a ready-to-copy command. See the [worker setup guide](docs/WORKER.md) for private CAs and other hardware.

## Container images

```text
ghcr.io/nelsondev/llm-tron/web:VERSION
ghcr.io/nelsondev/llm-tron/worker:VERSION
```

Replace `VERSION` with a published image tag such as `v1.0`. The worker image targets NVIDIA/CUDA and requires a compatible driver and NVIDIA Container Toolkit. See the [deployment guide](docs/README.md) for network access, HTTPS, storage, and backups, and the [worker guide](docs/WORKER.md) for setup and other hardware.

## Current scope

Training uses supervised LoRA (FP16, or BF16 for Gemma 3) with compatible Transformers causal language models. Model verification checks inference compatibility; it does not guarantee training compatibility or that a model fits in GPU memory. The app tracks one worker and runs one job at a time. QLoRA, multi-GPU training, and exact optimizer-state resume are not implemented.

Validation loss and exact-match scores are useful signals, but reviewing generated outputs remains important. Keep test examples independent of training and model selection.

## Documentation

- [Deployment guide](docs/README.md)
- [Worker guide](docs/WORKER.md)
- [Implementation guide](docs/LLM_UNDERSTANDING.md)
- [Release workflow](docs/RELEASING.md)

## Using trained models

Open a project’s **Models & adapters** section to find registered base models and completed adapters. Right-click or hold a card for chat, evaluation, and download actions. Adapter ZIPs contain the adapter files and a provenance manifest; they still require their exact base-model revision.

**Export merged model** queues a worker job that merges a LoRA adapter into its pinned base model and uploads a verified ZIP. Extract the ZIP and load the resulting folder with Hugging Face Transformers using `AutoTokenizer.from_pretrained(path)` and `AutoModelForCausalLM.from_pretrained(path)`. The download includes `llm-tron-manifest.json` with its source and software versions. Quantized base models, non-LoRA adapters, custom remote model code, and other export formats are not supported. The worker needs substantial free RAM and disk; the web service needs space for the archive. Both services must be updated to versions supporting merged export.
