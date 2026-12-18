# Connect a GPU worker

The worker executes one training or evaluation job at a time and connects to LLM-Tron over HTTP or HTTPS. It does not need an inbound port or access to the Docker socket.

## NVIDIA setup

Install a compatible NVIDIA driver, Docker, and NVIDIA Container Toolkit on the GPU host. Then start the published worker, replacing the URL with your app's address as reachable from the GPU machine:

```sh
docker run -d \
  --name llm-tron-worker \
  --restart unless-stopped \
  --gpus all \
  -e LLM_TRON_URL=http://192.168.1.10:8765 \
  -v llm-tron-worker:/work \
  ghcr.io/nelsondev/llm-tron/worker:v1.0
```

Replace the example IP with your app host’s LAN address. If the worker runs on another machine, ensure the app’s Docker port is bound to that address. HTTP is unencrypted, including worker credentials and job data, so use a trusted network; HTTPS is also supported.

The worker creates a pairing request and prints a short code. Find it with:

```sh
docker logs llm-tron-worker
```

In the app, open **Settings → Worker & GPU → Connect worker**, enter the code, check the worker name, and approve it. The worker connects automatically and stores its credential in the `llm-tron-worker` volume. Pairing requests expire after ten minutes; the worker requests a new code if needed. Stop any existing worker and wait until it shows offline before approving another.

For an app using a private CA, add these options to `docker run` before the image name, replacing the host path with your certificate:

```sh
-v /absolute/path/to/ca.pem:/config/ca.pem:ro \
-e LLM_TRON_CA_FILE=/config/ca.pem
```

The work volume contains the worker credential, model downloads, local job inputs, and checkpoints. Back it up as appropriate. Paired credentials can be revoked in Settings after queued and active work has finished.

Existing workers configured with `LLM_TRON_TOKEN_FILE` continue to use their current credential. The previous helper-based setup remains available for existing installations.

## Optional checkpoint graph checks

A training plan can run the project's saved validator on a fixed sample of validation prompts at checkpoints. The graph is frozen when the run or study is saved. These checks report observations only: validation loss still determines checkpoint selection and early stopping. The worker generates up to 128 tokens per example, which can temporarily use additional GPU memory and slow training; graph execution has a two-minute timeout. Automatic-study pruning at that checkpoint waits until its graph check finishes. Per-node counts and shortened output excerpts are recorded in run events, so they follow run data retention and deletion.

Graph API and embedding nodes make requests from the worker, so `localhost` refers to the worker container. Those requests can send validation inputs, references and generated responses to the configured service. For cloud inference presets, set the appropriate worker environment variable: `LLM_TRON_VALIDATOR_OPENAI_KEY`, `LLM_TRON_VALIDATOR_GEMINI_KEY`, or `LLM_TRON_VALIDATOR_CLAUDE_KEY`. Keys are not stored in graph definitions or run configuration. External services must be reachable from the worker; keys are sent only to the corresponding official HTTPS provider host.

Workers advertise `checkpoint_validator_v1`. Older workers will not claim runs that require checkpoint graph checks. Updating the worker requires rebuilding or pulling the updated worker image and restarting it when it is safe to interrupt the worker.

## Other hardware

The published worker image targets NVIDIA/CUDA. AMD ROCm and Intel XPU have experimental Docker configurations that require hardware validation; no prebuilt worker images for those paths are currently published. Native macOS workers are not supported. GPU drivers and device access must be configured on the host. Detection alone does not establish model, driver, or training compatibility. See the [implementation guide](LLM_UNDERSTANDING.md) for current support and limitations.
