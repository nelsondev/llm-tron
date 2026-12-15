# Implementation plan

> Historical design and planning notes. For the current implementation, see [LLM_UNDERSTANDING.md](LLM_UNDERSTANDING.md).

## Milestone 0: Discovery and proof of concept

Inspect the workspace and Mac, identify current hardware and OS, and verify current MLX/MLX-VLM APIs and model support. Prototype a tiny text-only LoRA run on a disposable dataset, cancellation and checkpoint saving. Test how to collect progress and memory information. Record a compatibility matrix with actual version numbers. Do not modify or interrupt the current Yumtron training job.

## Milestone 1: Projects and data

Create the application skeleton, persistent storage and project CRUD. Implement JSONL upload, example browser/editor, schema validation, deterministic versioned splits and duplicate warnings. Show label origin and test isolation. Add CSV mapping only after core JSONL works. Deliver responsive pages with error/empty/loading states.

Acceptance: a user can import a small dataset, inspect and edit a copy, create a dataset version, and reproduce its split without altering raw data.

## Milestone 2: Training worker

Implement local worker registration, capability reporting, a job queue, resource checks, one supported text trainer, logs and durable progress. Add checkpoint, cancellation, interrupted-run recovery, isolated dependencies and controlled filesystem paths. Collect configuration and environment provenance.

Acceptance: a small real run can start, report progress, be cancelled, and retain a usable checkpoint; app and worker restarts show accurate status. A completed job can be associated with an exact dataset and base model.

## Milestone 3: Evaluation and models

Add side-by-side base/adapter runs against validation and independently held-out examples; implement JSON/schema and task metrics with per-example review. Save model metadata, training lineage and evaluation reports. Support export/serving only for verified model/runtime combinations, and show incompatibility clearly.

Acceptance: a user can compare results on the same held-out data without inadvertently training on it; export or inference works end-to-end for at least one explicitly tested model.

## Milestone 4: Vision examples

Add image upload, local image storage, visual labeling and optional bounding boxes, schema checks and a verified VLM trainer. Include resource-safe image preprocessing and a small human-reviewed test set. Compare both text and image capabilities before and after training.

Acceptance: a small image dataset can be edited, trained and evaluated without mislabeled text-only runs being presented as vision training.

## Verification and deployment

Test meaningful API and worker behavior with temporary data, including interrupted jobs, cancellation, validation errors, split isolation and resource-limit errors. Exercise actual model inference on a small sample. Keep real user data and current model-serving services untouched. Provide installation and recovery instructions. If deploying the dashboard, inspect the user's existing infrastructure and agree the real host/runtime details from evidence; do not assume the Mac is part of Kubernetes.
