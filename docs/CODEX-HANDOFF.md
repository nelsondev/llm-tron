# Handoff for a new Codex session

> Historical design and planning notes. For the current implementation, see [LLM_UNDERSTANDING.md](LLM_UNDERSTANDING.md).

Read all files in this directory, inspect the actual environment, and begin with milestone 0. The user wants a separate reusable training application called **LLM-Tron**, with a web interface for creating datasets, training small language and vision models, tracking jobs and evaluating/exporting results for future applications. Prefer action and incremental working software, but verify assumptions about available hardware and frameworks.

## Known context (verify, do not assume unchanged)

- User workspace: `/home/nelr`; existing grocery project: `/home/nelr/apps/grocery-grouped`; cluster config: `/home/nelr/k8s`.
- Apple Silicon Mac is accessed as `nelr@192.168.1.6`; it has 16 GB unified memory and runs native Ollama. Its IP and availability may change. Do not store passwords or private keys in project files.
- Existing recipe data and experiment documentation: `/home/nelr/yumtron-finetune-data`. This data and its labels are private project assets: inspect as authorized and do not upload them externally or modify the originals.
- Example text training environment: `~/yumtron-qlora-trial/.venv` on the Mac. Vision training experiment: `~/yumtron-smolvlm2-trial` with its own `.venv312`, model, data, checkpoints and `logs/train.log`. Verify whether a job is running before resource-intensive work; do not interrupt it without authorization.
- A prior Qwen3 1.7B LoRA run completed. A Qwen3.5 2B training attempt coincided with a macOS WindowServer watchdog panic; the exact cause was not proven. A shorter SmolVLM smoke run worked. Resource pressure can affect the Mac and its inference service.
- Yumtron currently expects one model named `yumtron-smolvlm:latest`, but as of this handoff it was still training and had not been exported or served. Do not assume Ollama supports a given MLX vision adapter or that training text improves images.
- User's grocery SQLite data must not be cleared, overwritten or reset. This project is independent; do not change Yumtron, its Kubernetes deployment, or its data unless the user asks.

## First decisions

Find any applicable AGENTS.md instructions, confirm current worker reachability and available storage, select an app location and stack based on existing conventions, then create a small, testable vertical slice. Before promising model support, test training and serving using an isolated dataset and artifact. Document tested runtime and format compatibility. Avoid designing around personal IPs or usernames as hard-coded defaults.
