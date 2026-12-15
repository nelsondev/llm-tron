# Product definition

> Historical design and planning notes. For the current implementation, see [LLM_UNDERSTANDING.md](LLM_UNDERSTANDING.md).

## Goal

Let a developer build a usable task-specific model without manually assembling training scripts. Support multiple independent projects: each has its own task definition, examples, dataset versions, model versions and evaluation results. The primary deployment is a private household environment with a browser-accessible web UI and an Apple Silicon Mac doing local work.

## Core experience

1. Create a project, describe the task, and choose a text or image-and-text workflow.
2. Import examples or enter and edit them in the browser. For structured tasks, define the expected JSON fields and allowed values. Preview the exact input and target used for training.
3. Validate the dataset, create reproducible train/validation/test splits, inspect duplicates and prevent leakage. Make test-set isolation visible.
4. Choose a supported base model and a resource-aware training preset. Preview disk and memory estimates as estimates, not guarantees.
5. Launch a background job, navigate away, and return to see state, training and validation loss, throughput, memory, elapsed time, checkpoints, errors, and cancellation status.
6. Run evaluations on held-out data; compare the base and trained model on the same examples. Inspect individual outputs, schema validity and task-specific results.
7. Export a supported artifact or serve an approved model version through an API with clear provenance and health status.

## Design principles

- Simple, functional, mobile-friendly web UI. Keep advanced settings under an expandable section. Explain what is happening, including long validation periods and queueing.
- Local-first: training examples, checkpoints and inference stay on the user's machines unless the user explicitly chooses an external service.
- Keep raw examples, base models and previous versions intact. Operations such as dataset replacement, deleting models, or promoting a model must have clear effects and safeguards.
- A training run is an experiment, not evidence that a model is better. Model-generated labels should be visibly identified and human review encouraged.
- Be honest about capabilities: model families, vision support, adapter loading, output schemas and deployment formats must be verified individually.

## Initial scope

First support one user, one Mac worker, supervised fine-tuning of compatible small MLX text and vision-language models, LoRA/QLoRA where supported, JSONL and CSV imports, structured text examples, progress, cancellation, checkpoints and basic evaluation. Image examples and an editor for visible-food labels are a first-class goal, but a text-only dataset cannot train image recognition.

Keep first release narrow: do not promise all Hugging Face models, fully automatic high-quality labels, training from scratch, distributed jobs, multi-user collaboration, or general production-grade model hosting. Expand based on validated hardware and model compatibility.
