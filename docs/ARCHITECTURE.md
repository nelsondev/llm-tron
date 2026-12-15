# Architecture

> Historical design and planning notes. For the current implementation, see [LLM_UNDERSTANDING.md](LLM_UNDERSTANDING.md).

**Current deployment:** the worker runs in a Docker container on the NVIDIA WSL host, not on the Mac. See [DEPLOYMENT.md](DEPLOYMENT.md) for the implemented training preset, storage, security and limitations. The Mac and MLX references below describe the original design.

## Suggested components

- **Web app:** Vue with a straightforward responsive interface. Project, dataset, run and evaluation views should use real URLs and survive refresh.
- **Control API:** validates requests, stores project metadata and job state, schedules work and streams or polls progress. The implementation language can be chosen after inspecting the existing environment; favor maintainability over novelty.
- **Mac worker:** runs natively on Apple Silicon, owns isolated Python environments, downloads explicitly requested model artifacts, executes supported MLX trainers, observes jobs and reports progress. Do not assume macOS can be a Kubernetes node.
- **Storage:** persistent directories for raw and versioned datasets, model artifacts, logs and checkpoints; a small database such as SQLite for metadata. Store paths and content hashes with each run. Do not put the only copy of valuable data inside an ephemeral container.
- **Optional inference endpoint:** serving is a separate capability. Test whether the chosen runtime can load a particular base plus adapter, preserve vision support, return structured results, and expose the desired API before enabling promotion.

Prefer a worker-initiated connection or another authenticated, explicitly configured interface over unrestricted shell commands. Bind locally or to the trusted network as configured; do not assume a LAN is a security boundary. Limit uploads and paths, prevent directory traversal, never execute user-supplied shell commands, validate model identifiers, and avoid logging credentials or image content.

## Job lifecycle

A run is created from immutable dataset and configuration snapshots. States: queued, preparing, running, cancelling, cancelled, failed, interrupted, completed. Persist transitions and error details. On worker restart, detect interrupted runs and offer a truthful resume/restart path; do not silently claim an exact resume unless optimizer and data position are restored. Cancel a process tree gracefully, then force-stop after a bounded timeout; retain valid checkpoints.

Default to one training job per worker. Track PID/process identity carefully across restarts. Monitor memory pressure and available disk, set safe trainer limits where supported, and stop with an actionable error when thresholds are exceeded. OS crashes can still occur; never claim a memory cap guarantees safety. Avoid scheduling large model inference concurrently with training unless explicitly enabled.

## APIs and compatibility

Expose versioned endpoints for projects, dataset versions and examples, supported model capabilities, runs and checkpoints, evaluations, and worker health. UI should consume these APIs rather than communicate with the worker filesystem directly. Use an event stream or bounded polling with durable stored history; keep API errors and job events understandable.

If serving is added, document runtime differences and compatibility explicitly. An OpenAI-compatible API and an Ollama API have different protocols; an adapter may require merging or conversion. Preserve multimodal inputs, correct chat templates and structured output behavior. No new serving runtime is assumed proven for SmolVLM until tested.
