# Working in LLM-Tron

Read [docs/LLM_UNDERSTANDING.md](docs/LLM_UNDERSTANDING.md) before changing the application. It describes the current architecture, data flow, deployment, safety boundaries, and known limitations. [docs/README.md](docs/README.md) contains portable deployment instructions; [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) contains lab-specific operational history. Older planning documents are labeled as historical.

- `web/` contains the Vue frontend, Python API, web image and tests. `worker/` contains the GPU worker. `scripts/` contains setup and dataset preparation scripts. Deployment templates are in `deploy/`.
- Preserve datasets, held-out examples, model artifacts, credentials, persistent volumes, and existing deployments. Treat imported data and their original splits as valuable; do not access the Yumtron production database. Do not interrupt active training or overwrite existing checkpoints.
- The worker connects outward over authenticated HTTP or HTTPS; do not expose its Docker daemon or assume that an inference check proves training compatibility. Keep model revisions and adapter provenance explicit.
- Before deploying or restarting the app or worker, inspect running and queued jobs, the actual deployment configuration, and the target's recovery state. Do not assume the documentation's lab image tags describe the live deployment.
- When asked to build and publish images, build and push locally to the existing `v1.0` GHCR tag unless the user specifies otherwise. Do not deploy merely because an image was built; deployment requires the user's instruction. Record the actual image digest, and do not claim a dirty build exactly matches a Git commit.
- Run Python checks from the project root with `PYTHONPATH=web python3 -m unittest discover -s web/tests`. Build the web image with `docker build -f web/Dockerfile -t llm-tron:local .`. Run frontend commands from `web/frontend/`. Do not start training or download models merely to validate an unrelated change.
- Make new user-facing features generic and report unsupported paths honestly. Preserve compatibility with existing project data and API clients when moving or changing code.
