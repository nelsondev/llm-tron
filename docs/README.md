# Deploy LLM-Tron

LLM-Tron uses one application container and an optional GPU worker. The worker connects outward to the application over HTTP or HTTPS; it does not require an inbound port or access to the Docker socket.

## Application

For a local HTTP installation, run:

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

Visit **http://127.0.0.1:8765** and create the administrator account. The first visitor can perform setup, so complete it before making the app accessible to others.

For a worker on another machine, change the port binding to a LAN-accessible address, such as `-p 192.168.1.10:8765:8765` (replace the address with your app host’s LAN IP), and enter that address in the pairing dialog. HTTP traffic, including passwords and worker credentials, is unencrypted; use it only on a trusted network. For HTTPS, put the app behind a reverse proxy and set `LLM_TRON_SECURE_COOKIES=1`. Secure cookies are disabled by default so local HTTP works. If workers need a different app address from the one used in the browser, set `LLM_TRON_WORKER_URL` on the app to prefill that address in the pairing wizard.

## Worker

In the app, open **Settings → Worker & GPU → Connect worker**. On an NVIDIA GPU host, follow the [worker guide](WORKER.md) to start the published worker container and approve its pairing code in the app.

The GPU host needs a compatible NVIDIA driver and NVIDIA Container Toolkit. A private CA can be supplied during pairing. The app tracks one worker at a time; stop any existing worker and wait until it is offline before pairing a replacement. Existing environment-based worker tokens remain supported.

## Storage and accounts

The named volume `llm-tron-data` contains project records, snapshots, uploaded artifacts, account data, session secrets, and paired worker credential hashes. Back up the complete volume. Preserve `auth.sqlite3`, `session-secret`, and `validator-credential-key` together to retain accounts, sessions, and access to saved validator keys. Validator keys are encrypted at rest and are scoped to the account that saved them.

Worker model caches, job inputs, and local checkpoints are stored separately on the GPU host. Back up that work directory as appropriate. Administrators can revoke paired credentials in Settings after queued and active work has finished.

For implementation details, capabilities, and limitations, see the [implementation guide](LLM_UNDERSTANDING.md). The Kubernetes configuration and lab operations notes are environment-specific.
