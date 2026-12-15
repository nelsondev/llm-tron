# Training, data and evaluation

> Historical design and planning notes. For the current implementation, see [LLM_UNDERSTANDING.md](LLM_UNDERSTANDING.md).

The initial deployed trainer is the fixed NVIDIA text LoRA preset described in [DEPLOYMENT.md](DEPLOYMENT.md). The MLX, vision and evaluation workflows below are design goals and are not currently implemented.

## Dataset model

Store an immutable source copy and version derived datasets. Each example has a stable ID, task type, source/provenance, input, expected output, label origin (human, model-assisted, imported or unknown), review state, and optional image references. Support conversational examples with system/user/assistant messages, and image-and-text examples with valid, local image references and labels. Never fabricate image boxes or labels.

Import and export JSONL; provide CSV mapping for text examples. Validate required fields, messages, JSON schemas, label vocabularies, image readability and dimensions, size limits, empty answers and token lengths. Surface duplicates and near-duplicates, and split related records as groups with a reproducible seed. Test examples must not feed training or checkpoint selection. Report skipped, truncated and invalid examples explicitly; avoid silent truncation of labels. Treat quality checks as suggestions where they cannot be proven.

Review screens should show the exact prompt and expected completion and make it easy to correct errors. Model-generated labels are candidates, not ground truth. Build a small independent human-reviewed test set before declaring a trained model better.

## Worker and training

Start with an adapter-based supervised fine-tuning path; keep the base model unchanged. Record exact base model identifier and revision, tokenizer/chat template, adapter format, quantization method, trainer and dependency versions, seed, hyperparameters, dataset hashes, machine and timestamps. Track whether vision encoder, projector or language model weights are trainable. Training text-only examples does not improve image recognition and may affect general or vision behavior; test both before promotion.

Use small compatibility tests, isolated environments and short smoke runs before full jobs. Start with a single example per batch and conservative context length. Cap resource use where the trainer supports it; monitor system pressure and stop if unsafe. Smaller datasets reduce total time but not necessarily peak memory: sequence length, architecture, batch size and runtime drive memory. Validate model-specific runtime support rather than assuming a smaller parameter count is safe. Checkpoint periodically and make periodic validation costs visible. Log token loss as a training metric, not a direct accuracy measure.

## Evaluation

Compare base and trained checkpoints on the same held-out examples and generation settings. For structured outputs record valid JSON/schema rate, completeness, duplicates, hallucinated fields and domain metrics (e.g. per-ingredient grouping and recipe type/tag precision and recall). For photos evaluate food recall, false positives and bounding boxes against human-reviewed image annotations. Store per-example outputs, timings, and aggregate results with dataset/model versions. Include error bars or sample counts when practical. Do not tune against the final test set.

## Suggested presets

Expose safe starter presets but derive actual defaults from measured Mac capabilities and supported trainer flags. Show batch size, maximum sequence length, adapter rank, learning rate, iterations, checkpoint and validation intervals, limits and expected data handling. Keep full controls available with clear descriptions. Before importing or promoting a model, verify that its license and training-data permissions are appropriate for the user's chosen use; report requirements without inventing restrictions.
