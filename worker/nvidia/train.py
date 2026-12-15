"""Supervised LoRA trainer for supported PyTorch GPU workers.

Input JSON contains model, dataset (train/valid only), and output directory. It
uses a fixed conservative training profile. No test data or remote code is used.
"""
import json
import importlib.metadata
import os
import random
import re
import sys
from pathlib import Path

MODEL = 'HuggingFaceTB/SmolLM2-135M-Instruct'
REVISION = '12fd25f77366fa6b3b4b768ec3050bf629380bac'
MAX_TOKENS = 512
ALLOWED_LENGTHS = (512, 1024, 2048, 3072)


def validate_job(job):
    if not isinstance(job, dict) or not isinstance(job.get('model'), str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*', job['model']):
        raise ValueError('Invalid model ID')
    if not isinstance(job.get('revision'), str) or not re.fullmatch(r'[0-9a-f]{40}', job['revision']):
        raise ValueError('A pinned 40-character model revision is required')
    examples = job.get('dataset')
    if not isinstance(examples, list) or not examples:
        raise ValueError('Dataset must contain examples')
    for item in examples:
        if not isinstance(item, dict) or item.get('split') not in ('train', 'valid'):
            raise ValueError('Only train and validation examples are allowed')
        example = item.get('example')
        if not isinstance(example, dict) or not all(isinstance(example.get(k), str) and example[k].strip() for k in ('input', 'output')):
            raise ValueError('Each example requires nonempty input and output')
    if not any(item['split'] == 'train' for item in examples) or not any(item['split'] == 'valid' for item in examples):
        raise ValueError('Both train and validation examples are required')
    return examples


def encode_examples(tokenizer, rows, system_prompt, max_tokens):
    """Tokenize without truncation and return all over-limit identifiers."""
    encoded = {'train': [], 'valid': []}
    exceeded = []
    lengths = []
    for row in rows:
        example = row['example']
        prompt = ([{'role': 'system', 'content': system_prompt}] if system_prompt else []) + [{'role': 'user', 'content': example['input']}]
        full = prompt + [{'role': 'assistant', 'content': example['output']}]
        prefix = tokenizer.apply_chat_template(prompt, tokenize=True, add_generation_prompt=True)
        tokens = tokenizer.apply_chat_template(full, tokenize=True, add_generation_prompt=False)
        lengths.append(len(tokens))
        if len(tokens) > max_tokens:
            exceeded.append({'id': example.get('id'), 'split': row['split'], 'tokens': len(tokens)})
            continue
        if tokens[:len(prefix)] != prefix or len(tokens) <= len(prefix):
            raise ValueError('Unable to safely identify the assistant target in the model chat template')
        encoded[row['split']].append((tokens, [-100] * len(prefix) + tokens[len(prefix):]))
    return encoded, lengths, exceeded


def train(job_path, output_dir):
    import torch
    from device import device_name, peak_memory
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer, set_seed

    job = json.loads(Path(job_path).read_text())
    rows = validate_job(job)
    settings = job.get('settings', {})
    steps, rank, rate, seed = settings.get('steps', 10), settings.get('lora_rank', 8), settings.get('learning_rate', 0.0001), settings.get('seed', 42)
    if type(steps) is not int or not 1 <= steps <= 10000 or type(rank) is not int or rank not in (2, 4, 8) or type(seed) is not int or not 0 <= seed <= 2**31-1 or type(rate) not in (int, float) or not 0.000001 <= rate <= 0.001:
        raise ValueError('Invalid training settings')
    system_prompt = job.get('system_prompt', '')
    max_tokens = job.get('max_seq_length', MAX_TOKENS)
    if not isinstance(system_prompt, str) or len(system_prompt) > 50000 or type(max_tokens) is not int or max_tokens not in ALLOWED_LENGTHS:
        raise ValueError('Invalid system prompt or sequence length')
    device = device_name()
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    set_seed(seed)
    model_id, revision = job['model'], job['revision']
    tokenizer = AutoTokenizer.from_pretrained(model_id, revision=revision, trust_remote_code=False)
    if not tokenizer.chat_template:
        raise ValueError('This tokenizer has no chat template; select a compatible instruction model')
    encoded, lengths, exceeded = encode_examples(tokenizer, rows, system_prompt, max_tokens)
    print(json.dumps({'event': 'token_preflight', 'limit': max_tokens, 'count': len(lengths), 'max': max(lengths), 'over_limit': len(exceeded)}), flush=True)
    for start in range(0, len(exceeded), 20):
        print(json.dumps({'event': 'over_limit', 'examples': exceeded[start:start + 20]}), flush=True)
    if exceeded:
        raise ValueError(f'{len(exceeded)} examples exceed the configured {max_tokens}-token limit; no truncation was performed')
    model = AutoModelForCausalLM.from_pretrained(model_id, revision=revision, torch_dtype=torch.float16, attn_implementation='sdpa', trust_remote_code=False)
    context_limit = getattr(model.config, 'max_position_embeddings', None)
    if isinstance(context_limit, int) and max_tokens > context_limit:
        raise ValueError(f'Sequence limit {max_tokens} exceeds model context {context_limit}')
    model.config.use_cache = False
    model = get_peft_model(model, LoraConfig(r=rank, lora_alpha=2*rank, lora_dropout=0.05, task_type='CAUSAL_LM'))
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    model.to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=rate)
    random.seed(seed)
    model.train()
    for step in range(1, steps + 1):
        tokens, labels = random.choice(encoded['train'])
        input_ids = torch.tensor([tokens], device=device)
        target = torch.tensor([labels], device=device)
        optimizer.zero_grad(set_to_none=True)
        loss = model(input_ids=input_ids, labels=target).loss
        if not torch.isfinite(loss):
            raise RuntimeError('Training loss is non-finite')
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        print(json.dumps({'step': step, 'loss': round(loss.item(), 5), 'gpu_peak_bytes': peak_memory(), 'gpu_memory_metric': 'current' if device == 'mps' else 'peak'}), flush=True)
        if step % max(1, steps // 2) == 0 or step == steps:
            model.save_pretrained(output / f'checkpoint-{step}', safe_serialization=True)
    model.eval()
    losses = []
    with torch.no_grad():
        for index, (tokens, labels) in enumerate(encoded['valid'], 1):
            losses.append(model(input_ids=torch.tensor([tokens], device=device), labels=torch.tensor([labels], device=device)).loss.item())
            if index % 10 == 0 or index == len(encoded['valid']):
                print(json.dumps({'event':'validation_progress','completed':index,'total':len(encoded['valid'])}), flush=True)
    model.save_pretrained(output / 'adapter', safe_serialization=True)
    if job.get('evaluate_recipe'):
        model.gradient_checkpointing_disable()
        model.config.use_cache = True
        from recipe_metrics import score_prediction, aggregate
        sample_count = job.get('evaluation_samples', 8)
        if type(sample_count) is not int or not 1 <= sample_count <= 100:
            raise ValueError('Evaluation sample count must be between 1 and 100')
        validation = [row for row in rows if row['split'] == 'valid']
        selected = random.Random(seed).sample(validation, min(sample_count, len(validation)))
        comparisons = []
        for index, row in enumerate(selected, 1):
            example = row['example']
            messages = ([{'role': 'system', 'content': system_prompt}] if system_prompt else []) + [{'role': 'user', 'content': example['input']}]
            ids = tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=True, return_tensors='pt').to(device)
            outputs = {}
            for which in ('base', 'adapter'):
                from contextlib import nullcontext
                with torch.inference_mode(), (model.disable_adapter() if which == 'base' else nullcontext()):
                    generated = model.generate(ids, attention_mask=torch.ones_like(ids), max_new_tokens=512, do_sample=False, pad_token_id=tokenizer.eos_token_id)
                tail = generated[0, ids.shape[-1]:]
                text = tokenizer.decode(tail, skip_special_tokens=True)
                outputs[which] = {'output': text, 'generation_limit_reached': len(tail) >= 512 and int(tail[-1]) != tokenizer.eos_token_id, 'metrics': score_prediction(example['output'], text)}
            comparisons.append({'example_id': example['id'], 'input': example['input'], 'reference': example['output'], **outputs})
            print(json.dumps({'event':'evaluation_progress','completed':index,'total':len(selected)}), flush=True)
        evaluation = {'split':'model-labeled validation; not independent human ground truth', 'seed':seed,
                      'base':aggregate([x['base']['metrics'] for x in comparisons]),
                      'adapter':aggregate([x['adapter']['metrics'] for x in comparisons]), 'examples':comparisons}
        tmp = output / 'evaluation.json.tmp'
        tmp.write_text(json.dumps(evaluation, ensure_ascii=False))
        os.replace(tmp, output / 'evaluation.json')
    manifest_tmp = output / 'manifest.json.tmp'
    manifest_tmp.write_text(json.dumps({'model': model_id, 'model_revision': revision, 'tokenizer_revision': revision, 'max_seq_length': max_tokens, 'system_prompt_sha256': __import__('hashlib').sha256(system_prompt.encode()).hexdigest(), 'steps': steps, 'lora_rank':rank, 'learning_rate':rate, 'validation_loss': sum(losses) / len(losses), 'seed': seed, 'torch': torch.__version__, 'transformers': importlib.metadata.version('transformers'), 'peft': importlib.metadata.version('peft')}, indent=2))
    os.replace(manifest_tmp, output / 'manifest.json')
    print(json.dumps({'status': 'completed', 'validation_loss': sum(losses) / len(losses)}), flush=True)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit('usage: train.py JOB_JSON NEW_OUTPUT_DIRECTORY')
    train(sys.argv[1], sys.argv[2])
