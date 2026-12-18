# LLM-Tron usability roadmap

This is a plan for making the text-training workflow clear, dependable, and pleasant to use. It is divided into eight checkpoints so each can be implemented and reviewed independently. It is not a claim that the proposed features already exist.

**Status and scope:** The project chat, guided tour, and related interface changes described as local below are currently in the working tree and forwarded preview; they are not necessarily in the deployed release. Check the actual source and deployment before starting a checkpoint. Project chat persistence and one-shot response streaming have local implementations awaiting live worker validation; a resident inference process is not implemented. Merged-model export is implemented locally and still needs a real-worker validation. Changes to the web API or worker are called out because a polished interface alone cannot provide those capabilities.

## Shared principles

- Keep the project as the home for examples, dataset versions, runs, evaluations, validator, and chat. Preserve exact model revision and adapter provenance.
- Use the existing workspace header, card, dialog, menu, and accordion components. Maintain the simple dark theme, green identity, and blue selection state.
- Use plain language, show a useful next action, and put technical detail behind an accessible control. Don't imply that estimates, inference checks, validator results, or validation loss prove model quality or training compatibility.
- Keep examples as a list and project, dataset version, training, and evaluation cards as grids. Preserve pagination and avoid loading entire datasets or histories just to display a page.
- Support keyboard and touch, visible focus, narrow screens, reduced motion, loading and error states. Don't require color alone to communicate status.
- Preserve existing projects, snapshots, artifacts, accounts, credentials, and worker pairing. Don't interrupt active work or expose an inbound worker port. Check the live deployment and work state before any restart or rollout.
- After each checkpoint, review the result with a new and an established project, an offline worker, and realistic amounts of data where relevant. Verify frontend, API, and worker behavior appropriate to the change; do not start real training or download models just to validate unrelated UI work.

## Checkpoint 1 — Project chat people can return to

**Goal:** A project conversation can be resumed and clearly identifies the model and adapter used for every response.

**Already available locally:** Project-scoped chat, model and adapter selection, Markdown/code rendering, and an optional project-validator toggle. The local working tree now includes saved conversations and a one-shot streaming path. Live GPU/worker validation is still needed. Each response still loads a fresh inference process; resident inference is not implemented.

### Work

- [x] Design project-scoped conversations and messages in persistent storage. Record creation/update times, message state, input and output, and the exact base model ID/revision plus adapter run/attempt for generated messages. Preserve enough provenance when a model or adapter is later removed.
- [x] Add authenticated, project-scoped APIs for paginated conversation lists and messages, creating and renaming conversations, and deleting a conversation. Define ownership/visibility consistent with the existing shared workspace; do not assume per-user privacy.
- [x] Explicitly define how chat deletion handles associated worker tasks, streamed fragments, validator results, and retained artifacts. Ensure project deletion cleans up chat data without removing shared models.
- [x] Add a compact conversation list, new-chat action, automatic or editable title, rename, delete confirmation, and a clear empty state. Display model/adapter provenance when reopening a conversation.
- [x] Persist user messages and assistant state as they change. On refresh, reconnect the view to queued/running requests instead of submitting them twice; show interrupted or failed messages with a useful recovery action.
- [ ] Extend the worker and web protocol for incremental response delivery. A sequenced, persisted polling path is implemented locally; live GPU and reconnect validation remain outstanding. Use capability negotiation and authenticated, bounded events; support reconnect, ordering, partial output, cancellation, and cleanup without exposing a worker listener. Older workers must not silently claim unsupported work.
- [x] Add visible **Stop**, **Regenerate**, and **Copy** actions. Define whether regeneration creates a new response or replaces one; preserve prior provenance and avoid losing text on failure.
- [ ] Evaluate a persistent inference process separately (deferred; one-shot jobs remain the safe default): establish explicit memory ownership, idle unload, model/adapter switching, and arbitration with the existing single-worker job queue. Training and evaluations must not be displaced or interrupted unexpectedly. The initial chat milestone may stream from one-shot processes if a resident process is not ready.
- [x] Keep the validator opt-in, distinguish pending/pass/fail/error/skipped/measurement, preserve original unformatted text for validation, and require explicit approval for external requests. Decide which validation results, if any, are saved with a message; never persist provider API keys.
- [x] Ensure Markdown escapes raw HTML, unsafe links, and model-provided markup; keep fenced code readable on small screens and add a copy action that copies the original code.

**Done when:** A conversation survives refresh and navigation, remains scoped to its project, displays accurate model/adapter provenance, handles worker interruption and cancellation without duplicate generation, and communicates any feature unavailable on the connected worker. Streaming and resident loading must be described accurately if delivered in later substeps.

**Dependencies / decisions:** Conversation retention and shared-workspace visibility; streaming protocol and worker capability; queue and GPU memory ownership. Requires web/API and worker work, not just frontend changes.

## Checkpoint 2 — Understand what the worker is doing

**Goal:** Users can tell whether the app is working, waiting, or needs attention without reading raw logs.

**Already available:** Worker status and compact progress in the sidebar; a queue hold; training/evaluation progress and worker heartbeat data. Availability depends on what the worker actually reports.

### Work

- [x] Inventory the real states and progress events for model checking, loading, training, checkpointing, validation, evaluation, chat, cancellation, queue hold, and worker reconnection.
- [x] Design one compact activity component with a clear label, current phase, elapsed time where known, and an expandable view of current and queued work. Reuse the same language on the dashboard, sidebar, and detail dialogs.
- [x] Show indeterminate progress when a worker cannot report a meaningful total. Only show percentages or time estimates when supported by measured data; distinguish estimates from facts.
- [x] Explain offline, reconnecting, queue paused, waiting for a compatible worker, and interrupted states. Offer only actions that are valid for the actual state.
- [x] Map events through existing capability and lease handling; ignore stale updates, distinguish delayed status from completed work, and handle browser reconnect without restarting a task.
- [x] Keep raw output accessible from job details for troubleshooting while keeping the compact display readable.

**Done when:** A user can identify the current operation and what to do next for online, queued, paused, offline, and failed work. Progress never invents completion or a precision the worker does not report.

**Dependencies / decisions:** Some phases may require new worker events and versioned capability negotiation. Avoid polling or payload changes that regress page responsiveness.

## Checkpoint 3 — Training results that explain themselves

**Goal:** A run's overview makes it easy to understand what happened and what evidence is available.

**Already available:** Run details, loss charts, configuration/provenance, key events, checkpoint-validator observations, and actions for comparing outputs or chatting when artifacts are available.

### Work

- [x] Audit the result dialog for single runs, study trials, drafts, active runs, failed/interrupted runs, and missing/pruned artifacts.
- [x] Put status, selected model/revision, dataset, progress, and the available adapter/checkpoint near the top. Show which recorded checkpoint was best only when the data identifies it; distinguish best observed loss from the adapter actually retained.
- [x] Explain training versus validation loss and clarify that lower loss alone does not establish better responses. Label partial or pruned histories and gaps.
- [x] Make the checkpoint-validator state visible: enabled/disabled, last available check, and how to inspect recorded node results. Never imply these observations control checkpoint selection or early stopping.
- [x] Promote actions appropriate to the run: compare outputs, chat with the adapter, download available files, and edit/rerun. Disable unavailable actions with a plain explanation.
- [x] Make the graph and status readable on mobile and with keyboard navigation. Keep full logs and raw configuration available without overwhelming the overview.

**Done when:** A user can understand the run's state, locate its retained result, inspect its loss and validator evidence, and choose a meaningful next action without interpreting raw logs.

**Dependencies / decisions:** Existing APIs may need small, bounded summary fields. Don't fetch full event histories for every card merely to show a badge.

## Checkpoint 4 — Compare answers and make a decision

**Goal:** Make base-versus-adapter evaluation a clear, repeatable way to inspect improvement and regressions.

**Already available:** Adapter evaluations compare base and adapter against the same sampled validation examples; there are output views and graph validators. Human judgment workflows were removed at the user’s request.

### Work

- [x] Bring comparison into a focused view with the input, both outputs, model/adapter names, dataset version, prompt, and generation settings easy to inspect.
- [x] Provide navigation, search/filtering, and side-by-side output on larger screens; stack clearly on mobile. Preserve a stable example order and retain existing pagination.
- Removed by user request: human preference judgments are no longer exposed in the UI; existing data and API compatibility remain.
- [x] Let users run the project validator and filter by available pass/fail/error or changed outcomes. Show which graph revision/definition was used and disclose external-service requests.
- [x] Summarize validator disagreements without turning a small sample into a claim of general quality. Keep error, skipped, and missing outcomes distinct.
- [x] Explain that repeated selection on validation data can overfit the evaluation process. Keep held-out test data independent of training and checkpoint selection.

**Done when:** A user can compare both outputs for the same examples, inspect validator evidence, find regressions, and understand exactly what was evaluated.

**Dependencies / decisions:** Check existing judgment choices and saved-analysis semantics before designing filters. Large evaluation sets must remain paginated and avoid loading all output at once.

## Checkpoint 5 — A project home with a useful next step

**Goal:** A new or returning user can tell where to go next without being forced through a linear wizard.

**Already available locally:** Project overview links for examples, dataset versions, training, evaluation, and chat; a skippable guided tour; context-specific empty states.

### Work

- [x] Define a small, truthful project readiness model using already available summaries: working examples, at least one dataset version, verified model availability, completed training/evaluation, and worker connection. Keep loading, missing, and unavailable states distinct.
- [x] Show one suggested next action with a short reason, while leaving all project sections available. Do not claim a dataset is suitable or a model will fit solely because records exist.
- [x] Link directly to the relevant action and preserve user context. Suggested order: add examples, create a version, register a model/connect a worker, create a draft, evaluate, then chat/export.
- [x] Make empty states explain the first useful action. Preserve the rule that only human-rejected working examples are excluded from new snapshots; unreviewed examples are still eligible.
- [ ] Audit the tour after the project-scoped chat move. Its target text was updated locally; a desktop and mobile walkthrough remains to be verified.
- [x] Add a dataset-readiness entry point for format/empty-field/duplicate feedback and token-length checks where available. Label heuristics and avoid presenting them as a guarantee of data quality or leakage prevention.

**Done when:** A first-time user can find the next sensible action, and a returning user can resume without a tutorial or additional navigation. Suggested actions reflect loaded state and never silently alter data.

**Dependencies / decisions:** Reuse existing summaries where possible. Tokenizer-based readiness or stronger duplicate analysis may require a separately scoped worker/API capability.

## Checkpoint 6 — A useful model and adapter library

**Goal:** Users can understand, try, and export the result of a run without losing track of its origin.

**Already available:** Global model registration and verification; project-owned training adapters; limited adapter artifact downloads; a run-to-chat shortcut in the local working tree. Inference verification does not guarantee training compatibility.

### Work

- [x] Design a clear model/adapter library or views over the existing records. Show base model, pinned revision, status, known size where actually available, source run, and whether required artifacts still exist.
- [x] Provide contextual **Chat**, **Evaluate**, and **Download adapter** actions. Explain missing files, a removed base model, unavailable revision, or a worker that cannot handle the operation.
- [x] Plan and implement **Export merged model** as a tracked worker job: verify base-model revision and adapter integrity, check compatibility and available storage, merge into a new output, and retain source artifacts unchanged.
- [x] Define how large output files move from worker to application or are downloaded directly: the current artifact-upload size limit is not suitable for arbitrary merged models. Specify bounded/chunked transfer, integrity checks, access control, interruption/retry, cleanup, and disk accounting before implementing.
- [x] Record the merged output's source model/revision, adapter attempt, format, and merge software/version. Clearly report unsupported quantization, architecture, worker hardware, or export formats rather than promising universal support.
- [x] Provide understandable usage instructions and supported inference formats for the actual export. Add more formats only after implementing and validating each path.
- [ ] Validate a real model merge, cancellation, retrieval, and inference using an updated worker and supported hardware.

**Validation remaining:** A real merge with an updated worker and actual model has not yet been exercised; the local checks cover the protocol with synthetic archives and a mocked merge. Treat merged export as awaiting live validation before release.

**Done when:** Users can find a model or adapter, understand its provenance and availability, and use its supported actions. Merged export is complete only when the result is safely retrievable and verified end to end; a UI button or local worker file alone is insufficient.

**Dependencies / decisions:** This is substantial backend and worker work, not a frontend-only task. Agree on output location, storage/transfer limits, cancellation semantics, and compatibility before implementation.

## Checkpoint 7 — Failures with a way forward

**Goal:** Errors explain what happened and offer a safe, relevant recovery path.

### Work

- [ ] Inventory common failures: model access and gated models, unsupported architecture, worker offline, expired lease, missing adapter, invalid dataset, input length, memory exhaustion, external validator failure, and network interruption.
- [ ] Map structured error categories to short explanations and context-sensitive actions. Keep the original diagnostic available in an expandable details area; never expose tokens, API keys, or sensitive request content in error text.
- [ ] Distinguish retryable operations from interrupted work. Do not promise exact training resume or retry work automatically if doing so could duplicate a job or overwrite artifacts.
- [ ] Provide actions such as reconnect worker, open model settings, inspect the offending examples, adjust sequence length, retry a safe task, or open logs where each action is actually supported.
- [ ] Preserve form input and the last known useful state on recoverable errors. Handle timeouts and late responses without falsely marking a job complete or failed.

**Done when:** Common failure paths are understandable without a stack trace, preserve data, and present a valid next action. Unknown failures still show a safe generic message and accessible diagnostics.

**Dependencies / decisions:** May require typed API/worker errors; avoid parsing arbitrary traceback text as a source of truth.

## Checkpoint 8 — Interaction, accessibility, and consistency polish

**Goal:** The app feels coherent, responsive, and usable across screen sizes and input methods.

### Work

- [ ] Inventory shared buttons, icons, menus, cards, dialog actions, toolbars, form fields, and empty/loading states. Consolidate repeated patterns into existing shared components where practical.
- [ ] Add focused conveniences where useful: copy code/model IDs, consistent tooltips, sensible keyboard shortcuts, and preserving scroll/focus when dialogs close. Avoid intercepting typing or browser shortcuts.
- [ ] Review all project pages, training and evaluation dialogs, graphs, validator workspace, tour, and chat at desktop and mobile widths. Fix overflow, clipped menus, overlapping controls, unreadable graph labels, and inaccessible touch targets.
- [ ] Check keyboard-only navigation, visible focus, semantic labels, screen-reader status announcements, contrast, and controls that currently depend on hover, dragging, or color. Provide non-drag alternatives where needed.
- [ ] Use a small, consistent motion vocabulary for entry, progress, and selection; respect reduced-motion settings and avoid animation that delays work.
- [ ] Check loading and error states with slow and failed network requests, large collections, long model names, and long/untrusted generated text. Retain lazy loading and pagination.

**Local progress:** Shared dialogs now contain keyboard focus and restore it on close; card context menus restore focus after actions and describe their keyboard and touch gestures. The validator node menu supports keyboard entry into categories, graph ports support selecting an output then an input, and the tour contains focus and announces its steps. Shared styles improve touch targets, mobile text wrapping, dialog footers and reduced motion. Model cards offer copyable model IDs. Existing loss charts provide accessible textual results. Frontend checks and a production frontend build cover compilation; a hands-on browser audit of all desktop/mobile pages, keyboard and screen-reader behavior, contrast, slow-network states, and graph interactions is still required before marking this checkpoint complete.

**Done when:** The key workflows are usable with keyboard and touch at common screen sizes, visible controls have consistent behavior, and motion or layout changes do not obscure information or block work.

## Suggested order and release boundaries

1. Start with **1: persistent chat**, delivering persistence before streaming or resident inference if needed.
2. Build **2: worker activity**, coordinating new event types with any streaming work.
3. Deliver **3: run results**, then **4: comparison**, using the same evidence and provenance language.
4. Add **5: project guidance** once the actions it recommends are reliable.
5. Tackle **6: model library and merged export** after agreeing on storage and transfer design; the library can ship before merging.
6. Apply **7: recovery** and **8: accessibility/interaction polish** throughout, then finish each as a dedicated audit.

Each checkpoint can be reviewed in the forwarded local preview. Publishing images, restarting the worker, deploying, or pushing source requires the user's instruction for that action; do not infer deployment approval from an instruction to implement locally. Record actual image digests and source state when a rollout is authorized.
