# LLM-Tron

**A clear, self-hosted workspace for turning examples into a fine-tuned language model.**

LLM-Tron brings datasets, LoRA training, and evaluation together in one straightforward interface. Create a project, bring your examples, make a dataset snapshot, and follow a run from draft to finished adapter—all without piecing together a collection of scripts and dashboards.

It is designed to be understandable at a glance: your data, model choices, training settings, progress, and results stay visible and connected. The interface is deliberately simple, with a live worker console, useful summaries, and room to inspect the details when you need them.

## From examples to evaluation

1. **Prepare your data.** Add or edit examples in the workspace, or import JSONL containing `input` / `output` or `prompt` / `completion` pairs. Track review state and provenance, and inspect dataset health at a glance.
2. **Create a snapshot.** Freeze a version of your working examples with training, validation, and test splits. Related groups and exact duplicate inputs stay together; you can also preserve explicit splits.
3. **Choose a model and train.** Register a Hugging Face model at a pinned revision, create a LoRA run, and queue it for your worker. Compare configurations with parameter sweeps and follow progress in the UI.
4. **Inspect the results.** Review training activity and validation loss, download available adapter artifacts, and run evaluations against the same validation examples. Inspect generated outputs alongside their references.

```text
Your examples → Dataset snapshot → LoRA training → Evaluate and inspect
```

LLM-Tron keeps your working examples separate from immutable snapshots, so you can continue refining your data without changing the dataset behind an existing run. It records model revisions, prompts, and run settings to make experiments easier to understand later.

## Why LLM-Tron?

- **A focused UI.** The important parts of a training workflow are visible together, without making you learn a large platform first.
- **Your infrastructure, your data.** Run the application yourself; project records and artifacts stay in your configured persistent storage.
- **A small deployment.** One application container serves the UI and API. A separate worker connects outward over HTTPS, so it does not need an inbound port or a Docker socket.
- **Experiments with context.** Dataset versions, pinned model revisions, prompts, run settings, and available artifacts stay associated with the work that produced them.
- **Feedback you can inspect.** See activity, review and provenance summaries, training progress, validation loss, and evaluation outputs without losing sight of the underlying examples.

## Get started

You can explore the workspace with just the application container. To train or run evaluations, connect a compatible worker afterward.

### 1. Start the application

Clone the repository and run Docker Compose from its root:

```sh
git clone https://github.com/nelsondev/llm-tron.git
cd llm-tron

# Use a long random secret; the worker will need the same value.
export LLM_TRON_WORKER_TOKEN="$(openssl rand -hex 32)"

# For local HTTP access only. Use HTTPS and secure cookies for a shared deployment.
export LLM_TRON_SECURE_COOKIES=0

docker compose -f deploy/compose.app.yaml up -d --build
```

Open **http://127.0.0.1:8765**, create the first administrator account, and choose an account registration policy. The application stores its data in the `llm-tron-data` Docker volume. Keep the worker token somewhere safe if you plan to connect a worker.

For access beyond your local machine, put the app behind an HTTPS reverse proxy and use secure cookies. The first visitor can create the administrator account, so complete initial setup before exposing the service. See the [deployment guide](docs/README.md) for binding, TLS, account recovery, and backup details.

### 2. Connect a worker

For NVIDIA, the worker host needs a working GPU driver and NVIDIA Container Toolkit. Configure a persistent work directory and a token file containing the same worker token, then point the worker at the application's **HTTPS** address:

```sh
export LLM_TRON_URL=https://your-app-host
export LLM_TRON_CONFIG_DIR=/absolute/path/to/config  # contains a file named token
export LLM_TRON_WORK_DIR=/absolute/path/to/worker-data

docker compose -f deploy/compose.worker-nvidia.yaml up -d --build
```

The worker directory must be writable by UID 1000. If your app uses a private CA, configure `LLM_TRON_CA_FILE` as described in the [worker guide](docs/WORKER.md). Worker status and activity appear in the workspace.

NVIDIA is the exercised GPU path. Experimental Docker configurations are also provided for AMD ROCm and supported Intel XPU devices, plus a native Apple Silicon MPS installer; these paths need validation on your hardware. See the [deployment guide](docs/README.md) and [worker guide](docs/WORKER.md) for details.

### 3. Create your first project

Create a project, add or import at least three independent groups of examples, and create a dataset version. Register a compatible model with its full pinned revision, create a run draft, and queue it when the worker is ready. When the run completes, inspect its validation loss and artifacts, then evaluate the adapter against validation examples.

A minimal JSONL file looks like this:

```jsonl
{"input":"Summarize: The launch is scheduled for Friday.","output":"The launch is on Friday."}
{"input":"Summarize: The meeting moved to Monday morning.","output":"The meeting is Monday morning."}
{"input":"Summarize: The report is due next Wednesday.","output":"The report is due Wednesday."}
```

See the [deployment guide](docs/README.md) for split handling and worker configuration.

## Published images

Versioned images and downloadable archives are published with [GitHub releases](https://github.com/nelsondev/llm-tron/releases):

```text
ghcr.io/nelsondev/llm-tron/web:VERSION
ghcr.io/nelsondev/llm-tron/worker:VERSION
```

Replace `VERSION` with a release tag, such as `v1.0`. The worker image is for NVIDIA/CUDA. Package visibility and authentication depend on the GitHub package settings. The Compose quick start above builds from the checked-out source.

## What to expect

LLM-Tron currently tracks one worker and runs one job at a time. Its trainer uses FP16 supervised LoRA with compatible Hugging Face Transformers causal language models, chat templates, and PEFT mappings. The worker checks inference compatibility when registering a model; that check does not guarantee the model can be trained or will fit in GPU memory.

Validation loss and exact-match scores are useful signals, not proof that a model is better. Different wording can be correct, and generated references are not a substitute for human review. Keep test examples independent of training and model selection. QLoRA, multi-GPU training, arbitrary model architectures, and exact optimizer-state resume are not implemented.

## Documentation

- [Deployment and setup](docs/README.md) — app, worker, storage, authentication, and alternative hardware paths
- [Worker guide](docs/WORKER.md) — configuration, devices, and operations
- [Implementation guide](docs/LLM_UNDERSTANDING.md) — architecture, data flow, capabilities, and limitations
- [Release workflow](docs/RELEASING.md) — publishing container images and release archives

## Development

The frontend is Vue 3 and Vite; the application API is Python; the worker uses PyTorch and Hugging Face tooling. From the repository root:

```sh
# API and worker-related checks
PYTHONPATH=web python3 -m unittest discover -s web/tests

# Frontend checks and build
cd web/frontend
npm ci
npm test
npm run build
```

Build the application image from the repository root with `docker build -f web/Dockerfile -t llm-tron:local .`.
