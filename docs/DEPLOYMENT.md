# LLM-Tron deployment

**Historical lab notes:** parts of this file describe earlier presets and images. For current capabilities and layout, start with [LLM_UNDERSTANDING.md](LLM_UNDERSTANDING.md) and the latest rollout section below. Inspect the live cluster before deploying.

Open https://llm.home.lab from a client using home DNS and the existing lab CA. The control API and Vue interface run in the `llm-tron` Kubernetes namespace. A single NVIDIA worker container runs on the Docker Desktop WSL host; it connects outward over HTTPS using the existing lab CA and a dedicated worker token. The container publishes no ports and has no Docker socket. Docker Desktop and WSL must be running for its `unless-stopped` restart policy to take effect. The Mac is not used.

## Start a text training test

1. Create a text project and add or import at least three independent groups of examples. JSONL requires string `input` and `output` fields; optional `label_origin`, `review_state`, and `group_key` fields track provenance. Each example must fit within 512 tokens after formatting; examples over the limit fail the run rather than being silently truncated.
2. Create a dataset version. Related groups and exact duplicate inputs stay in the same split. Train, validation and test sets are saved in the snapshot; the worker receives only train and validation examples. Approximate proportions depend on group sizes.
   Use **Export ZIP** on a version to download `train.jsonl`, `validation.jsonl`, a manifest and README. The export includes frozen input/output strings, label/review status and available source provenance. Test and separately held-out examples are excluded. The manifest's system prompt is the current project default and may differ from the prompt recorded by a run.
3. In Training, create and queue a run draft with the supported SmolLM2 135M Instruct preset.
4. Open run details to see progress, validation loss, and downloadable adapter and checkpoint files. The model downloads to the NVIDIA worker on first use. One job runs at a time. The general text preset uses 10 steps, batch size 1, LoRA rank 8 and a 512-token limit. Yumtron has a separate prompt-preserving 3,072-token recipe preset and validation comparison; see [LLM_UNDERSTANDING.md](LLM_UNDERSTANDING.md). These small runs do not establish that a model has improved. The final test split is not automatically evaluated.

A synthetic live test project named **LLM-Tron training smoke test** is retained in the app. It completed a 10-step GPU run and transferred the final adapter and step-5/step-10 checkpoints. A separate staging test verified cancellation, interruption on worker restart and authenticated, hash-verified artifact downloads. The live adapter was loaded on the GPU and used to generate a short response.

## Storage and security

The `nfs` PVC `llm-tron-data` uses the NAS provisioner at `192.168.1.4:/volume1/kubernetes/dynamic` and has a Retain reclaim policy. SQLite metadata, examples, original imports, versions, job events and uploaded artifacts live under `/data` on that PVC. The 20 GiB request is not necessarily a NAS quota. GPU worker copies of job inputs, checkpoints and Hugging Face model cache live under `~/llm-tron-worker/work` on the NVIDIA host. The worker uploads the supported adapter/configuration files and manifest to the PVC after training or cancellation; a machine failure before upload can leave a checkpoint only on the worker. Do not delete either storage location when troubleshooting.

The app has no user authentication: anyone who can reach the private ingress can read and modify data, start or cancel runs, and download artifacts. HTTPS uses a copy of the existing `home-lab-tls` wildcard secret. Clients and the worker need the existing mkcert CA. When the lab certificate or CA rotates, refresh the namespace secret and, if the CA changed, the worker's CA file and restart the worker.

## Operations and recovery

```sh
kubectl -n llm-tron get pods,pvc,ingress
kubectl -n llm-tron logs deployment/llm-tron
# On the NVIDIA host:
docker ps --filter name=llm-tron-worker
docker logs llm-tron-worker
```

Worker configuration and its credential live in `~/.config/llm-tron/` on the NVIDIA host. The Kubernetes worker credential is secret `llm-tron-worker`; rotate the worker credential at both ends together and restart the corresponding processes. Do not print or commit worker credentials. The stopped `llm-tron-heartbeat-backup` and `llm-tron-train1-backup` containers are retained for rollback.

The current NVIDIA image is `llm-tron-worker:generic-1`; `llm-tron-before-generic-1` is the stopped previous worker container. To rebuild a worker image, copy `worker/nvidia/Dockerfile.trainer`, `train.py`, `runner.py`, `inference.py`, `device.py` and `diagnose.py` to a build directory on the NVIDIA host and run `docker build -f Dockerfile.trainer -t llm-tron-worker:TAG .` there. Before replacing the container, confirm that no LLM-Tron training or inference task is active. Preserve the existing read-only `/config` and persistent `/work` mounts, GPU access, outbound HTTPS configuration and restart policy. The Docker daemon is not exposed over the network.

The worker reports an interrupted run after restart rather than claiming an exact resume; optimizer state and data position are not restored. Queued runs can be cancelled; running cancellation terminates the trainer and uploads any complete checkpoints. A lost worker lease is marked interrupted after five minutes when a worker next polls. Check local worker files if an interruption happened before artifact upload. For a consistent SQLite backup, stop the deployment and copy the database and artifacts from the retained PVC, then restore the deployment; preserve the original. A pod restart retains the PVC.

Removing a project from Project settings hides it without deleting its examples, snapshots, runs or artifacts. The app prevents removal while its work is queued or active. To recover a removed project, use a SQLite maintenance session on the PVC and set `projects.deleted_at` to `NULL` for its project ID; take a consistent backup first.

Runs, evaluation tasks and model catalog entries can also be removed from the workspace after their active work has stopped. Removal is reversible: metadata and artifacts remain on storage. Restore an entry by clearing its `deleted_at` field in the corresponding `runs`, `worker_tasks` or `model_catalog` table during a backed-up maintenance session. Cancelling a running evaluation asks its worker to terminate the inference process; the status remains `cancelling` until the worker confirms it has stopped.

The training worker supports only the listed text base model, with configurable recipe LoRA settings. Registered safetensors text models that pass a CUDA inference check can be used in the playground and standalone validation evaluations; this does not verify them for training. Vision training, training on arbitrary models, merged exports, persistent inference serving, exact resume, and full user authentication remain unimplemented.

## Build and deploy

```sh
docker build -f web/Dockerfile -t registry.home.lab/llm-tron:TAG .
docker push registry.home.lab/llm-tron:TAG
# Update the image in deploy/kubernetes.yaml first.
kubectl apply -f deploy/kubernetes.yaml
kubectl -n llm-tron rollout status deployment/llm-tron
```

To refresh the existing wildcard TLS secret without printing the private key:

```sh
kubectl -n grocery get secret home-lab-tls -o json | python3 -c 'import sys,json; s=json.load(sys.stdin); print(json.dumps({"apiVersion":"v1","kind":"Secret","metadata":{"name":"home-lab-tls","namespace":"llm-tron"},"type":s["type"],"data":s["data"]}))' | kubectl apply -f -
```

The imported Yumtron recipe project has additional frozen-split, provenance and held-out review safeguards; see [LLM_UNDERSTANDING.md](LLM_UNDERSTANDING.md).

## Registered model training

New training drafts can select an inference-verified catalog model and its pinned revision. The NVIDIA worker advertises `dynamic_model_v1`, passes the selected revision into the trainer, and records it in the artifact manifest. Inference verification does not guarantee training will fit: the worker requires a supported Transformers causal language model, a compatible chat template and PEFT LoRA mapping, model context large enough for the configured sequence, and sufficient GPU memory. The trainer uses FP16 LoRA, not QLoRA; it does not execute model-supplied remote code. Unsupported or out-of-memory runs report failure. The 3,072-token and 10,000-step trainer limits still apply.

The worker image `llm-tron-worker:dynamic-model-1` replaces `llm-tron-worker:eval-workspace-1`; the stopped `llm-tron-before-dynamic-model-1` container is retained for rollback. Verify that no worker tasks or training runs are queued or active before changing containers.

## GPU backend rollout

The app image before the account rollout was `registry.home.lab/llm-tron:gpu-backends-2`; the NVIDIA worker image is `llm-tron-worker:gpu-backends-1`. The stopped container `llm-tron-before-gpu-backends-1` is retained for rollback. The worker reports its selected backend in the app's worker status. Do not replace or restart a worker while it has an active or queued task.

The app accepts individual artifact uploads up to 16 MiB; larger single adapter files still require a chunked-transfer implementation. A previous cancelling run's 6,304,096-byte checkpoint was recovered and uploaded after increasing this limit; existing artifacts were retained. NVIDIA device discovery and a small isolated forward/backward check passed; AMD ROCm, Intel XPU and macOS MPS require hardware validation. See the main README and worker README for portable deployment and device requirements.

## Account setup and recovery

The current app image is `registry.home.lab/llm-tron:generic-core-1`. Inspect the live image before future changes.

The account-enabled app uses a separate persistent `/data/auth.sqlite3` for accounts and server-side sessions and `/data/session-secret` for the Flask session secret. Back up these files together with the existing app database and artifacts. Never include their contents or credentials in logs or commits.

Open the app over HTTPS, create the administrator account, and choose account creation policy. The first visitor can complete initial setup without a separate token. The setup endpoint refuses further setup once an account exists. Change the policy and manage members in Settings. Browser accounts share existing projects; worker authentication remains separate.

There is no email-based password reset. To avoid lockout, preserve the persistent account database, session secret, and administrator credentials; recovery from a lost administrator password requires a deliberate backed-up maintenance procedure. Do not delete the account database to reset a password, since that would reopen initial setup. `LLM_TRON_SECURE_COOKIES=0` is only appropriate for isolated local HTTP development.

The deployment readiness probe for the account-enabled gateway is `/healthz`; `/api/v1/projects` requires an authenticated browser session. Inspect active and queued work before changing the app image or probes.

## Validator and checkpoint-check rollout — 2026-12-18

The locally built `v1.0` images from source commit `857dac23262c2ff8561d52c26847f4171d043d5d` were pushed to GHCR and deployed. The web deployment in namespace `llm-tron` uses `ghcr.io/nelsondev/llm-tron/web@sha256:2af7ee57a91c5247c66a2c556035c3c66bdef03f5d85e4d33e4fe2f63b16638e` with the existing `llm-tron-fresh-data` PVC. The NVIDIA worker on Gerald uses `ghcr.io/nelsondev/llm-tron/worker@sha256:d21379ed52ee11d10f53eac78db72113bc1d7e08770ebf59c5b0958afc2890e3`, the existing `/work` volume, and its prior environment overrides and GPU access. The stopped `llm-tron-worker-before-857dac2` container is retained for rollback.

The web rollout and health endpoint passed, the worker reconnected and advertised `checkpoint_validator_v1`, and the packaged validator runtime passed a small synthetic graph check inside the running worker. CPU training-loop and isolated graph-runtime checks passed before deployment; no live GPU training run was started as part of this rollout. Checkpoint graph validation is opt-in and may increase training time and GPU memory use. The web and worker images are both published under `v1.0`; this rollout did not create a new release tag.
