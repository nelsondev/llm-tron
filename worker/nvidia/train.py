"""Supervised LoRA trainer for supported PyTorch GPU workers.

Input JSON contains model, dataset (train/valid only), and output directory. It
uses a fixed conservative training profile. No test data or remote code is used.
"""
import json
import importlib.metadata
import os
import random
import shutil
import re
import gc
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


def choose_sequence_limit(lengths, ceiling):
    """Choose the smallest supported limit covering the complete snapshot."""
    if not lengths:
        raise ValueError('Dataset must contain examples')
    selected = next ( (limit for limit in ALLOWED_LENGTHS if max(lengths) <= limit <= ceiling), None)
    if selected is None:
        raise ValueError('Dataset exceeds the allowed sequence length; no truncation was performed')
    return selected


def resolve_attention(settings, config):
    """Preserve legacy SDPA unless the job explicitly selects a mode."""
    selected=settings.get('attention_implementation','sdpa')
    if selected not in ('auto','eager','sdpa'):
        raise ValueError('Invalid attention implementation')
    if selected == 'auto':
        return 'eager' if getattr(config,'model_type','') == 'gemma3_text' else 'sdpa'
    return selected


def train(job_path, output_dir):
    import torch
    from device import device_name, peak_memory, model_dtype, memory_metrics, release_unused_cache, configure_auto_cuda_memory_limit
    from peft import LoraConfig, get_peft_model
    from transformers import AutoConfig, AutoModelForCausalLM, AutoTokenizer, set_seed

    job = json.loads(Path(job_path).read_text())
    rows = validate_job(job)
    settings = job.get('settings', {})
    steps, rank, rate, seed = settings.get('steps', 10), settings.get('lora_rank', 8), settings.get('learning_rate', 0.0001), settings.get('seed', 42)
    if type(steps) is not int or not 1 <= steps <= 10000 or type(rank) is not int or not (1 <= rank <= 64 if settings.get('settings_version') == 2 else rank in (2, 4, 8)) or type(seed) is not int or not 0 <= seed <= 2**31-1 or type(rate) not in (int, float) or not 0.000001 <= rate <= 0.001:
        raise ValueError('Invalid training settings')
    system_prompt = job.get('system_prompt', '')
    max_tokens = job.get('max_seq_length', MAX_TOKENS)
    if not isinstance(system_prompt, str) or len(system_prompt) > 50000 or type(max_tokens) is not int or max_tokens not in ALLOWED_LENGTHS:
        raise ValueError('Invalid system prompt or sequence length')
    device = device_name()
    fraction=configure_auto_cuda_memory_limit(device, settings.get('settings_version') == 2 and settings.get('auto_batch_size') is True)
    if fraction is not None:
        job['cuda_allocator_fraction']=fraction
        print(json.dumps({'event':'gpu_memory_limit','fraction':fraction}),flush=True)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    set_seed(seed)
    model_id, revision = job['model'], job['revision']
    print(json.dumps({'event':'phase','phase':'loading_tokenizer'}),flush=True)
    tokenizer = AutoTokenizer.from_pretrained(model_id, revision=revision, trust_remote_code=False)
    if not tokenizer.chat_template:
        raise ValueError('This tokenizer has no chat template; select a compatible instruction model')
    encoded, lengths, exceeded = encode_examples(tokenizer, rows, system_prompt, max_tokens)
    print(json.dumps({'event': 'token_preflight', 'limit': max_tokens, 'count': len(lengths), 'max': max(lengths), 'over_limit': len(exceeded)}), flush=True)
    for start in range(0, len(exceeded), 20):
        print(json.dumps({'event': 'over_limit', 'examples': exceeded[start:start + 20]}), flush=True)
    if exceeded:
        raise ValueError(f'{len(exceeded)} examples exceed the configured {max_tokens}-token limit; no truncation was performed')
    if settings.get('auto_sequence_length') is True:
        selected_limit = choose_sequence_limit(lengths, max_tokens)
        print(json.dumps({'event': 'sequence_selected', 'limit': selected_limit, 'max_tokens': max(lengths), 'ceiling': max_tokens}), flush=True)
        job['max_seq_length'] = selected_limit
        max_tokens = selected_limit
    config = AutoConfig.from_pretrained(model_id, revision=revision, trust_remote_code=False)
    attention=resolve_attention(settings,config)
    job['attention_implementation']=attention
    print(json.dumps({'event':'attention_implementation','implementation':attention}),flush=True)
    print(json.dumps({'event':'phase','phase':'loading_model'}),flush=True)
    model = AutoModelForCausalLM.from_pretrained(model_id, revision=revision, config=config, torch_dtype=model_dtype(config, device), attn_implementation=attention, trust_remote_code=False)
    context_limit = getattr(model.config, 'max_position_embeddings', None)
    if isinstance(context_limit, int) and max_tokens > context_limit:
        raise ValueError(f'Sequence limit {max_tokens} exceeds model context {context_limit}')
    model.config.use_cache = False
    version = settings.get('settings_version')
    if version is not None and (type(version) is not int or version not in (1, 2)):
        raise ValueError('Unsupported training settings version')
    advanced = version == 2
    if advanced:
        from training_plan import validate
        validate(settings, len(encoded['train']))
    target_modules = ['q_proj', 'v_proj'] if getattr(config, 'model_type', '') == 'gemma3_text' else None
    alpha = settings['lora_alpha'] if advanced else 2*rank
    dropout = settings['lora_dropout'] if advanced else 0.05
    model = get_peft_model(model, LoraConfig(r=rank, lora_alpha=alpha, lora_dropout=dropout, task_type='CAUSAL_LM', target_modules=target_modules))
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    model.to(device)
    print(json.dumps({'event':'phase','phase':'training'}),flush=True)
    if advanced:
        train_advanced(torch, model, tokenizer, encoded, settings, device, output, job, lengths)
    else:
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
            value=round(loss.item(), 5)
            del loss, input_ids, target
            released=release_unused_cache(device,step)
            print(json.dumps({'step': step, 'loss': value, 'gpu_cache_released':released, **memory_metrics(device)}), flush=True)
            if step % max(1, steps // 2) == 0 or step == steps:
                print(json.dumps({'event':'phase','phase':'saving_checkpoint'}),flush=True)
                model.save_pretrained(output / f'checkpoint-{step}', safe_serialization=True)
                print(json.dumps({'event':'phase','phase':'training'}),flush=True)
        print(json.dumps({'event':'phase','phase':'validating'}),flush=True)
        validation_loss = evaluate(torch, model, encoded['valid'], device)
        print(json.dumps({'event':'phase','phase':'saving_adapter'}),flush=True)
        model.save_pretrained(output / 'adapter', safe_serialization=True)
        write_manifest(output, job, settings, validation_loss)
        print(json.dumps({'status': 'completed', 'validation_loss': validation_loss}), flush=True)


def evaluate(torch, model, examples, device):
    model.eval()
    losses = []
    with torch.no_grad():
        for index, (tokens, labels) in enumerate(examples, 1):
            loss = model(input_ids=torch.tensor([tokens], device=device), labels=torch.tensor([labels], device=device)).loss
            if not torch.isfinite(loss):
                raise RuntimeError('Validation loss is non-finite')
            losses.append(loss.item())
            if index % 10 == 0 or index == len(examples):
                print(json.dumps({'event':'validation_progress','completed':index,'total':len(examples)}), flush=True)
    return sum(losses) / len(losses)


def write_manifest(output, job, settings, validation_loss, **extra):
    manifest = {'model':job['model'], 'model_revision':job['revision'], 'tokenizer_revision':job['revision'],
                'max_seq_length':job.get('max_seq_length', MAX_TOKENS),
                'system_prompt_sha256':__import__('hashlib').sha256(job.get('system_prompt', '').encode()).hexdigest(),
                'steps':settings.get('steps',10), 'lora_rank':settings.get('lora_rank',8),
                'learning_rate':settings.get('learning_rate',0.0001), 'validation_loss':validation_loss,
                'seed':settings.get('seed',42), 'torch':__import__('torch').__version__,
                'transformers':importlib.metadata.version('transformers'), 'peft':importlib.metadata.version('peft')}
    if settings.get('settings_version') == 2:
        manifest['training_settings'] = dict(settings)
    if job.get('attention_implementation'):
        manifest['attention_implementation'] = job['attention_implementation']
    if job.get('cuda_allocator_fraction') is not None:
        manifest['cuda_allocator_fraction'] = job['cuda_allocator_fraction']
    manifest.update(extra)
    tmp=output/'manifest.json.tmp'
    tmp.write_text(json.dumps(manifest, indent=2))
    os.replace(tmp,output/'manifest.json')


def add_adapter_penalty(torch, model, l1, l2):
    """Accumulate L1 and L2 gradients on trainable weights once per step."""
    if not l1 and not l2:
        return
    weights=[parameter for parameter in model.parameters() if parameter.requires_grad]
    if not weights:
        raise ValueError('No trainable weights for adapter regularization')
    penalty=sum((l1 * parameter.abs().sum() if l1 else 0) + (l2 * parameter.square().sum() if l2 else 0) for parameter in weights)
    if not torch.isfinite(penalty):
        raise RuntimeError('Adapter regularization penalty is non-finite')
    penalty.backward()


def train_advanced(torch, model, tokenizer, encoded, settings, device, output, job, lengths):
    from training_plan import batches, lr_multiplier
    from device import memory_metrics, release_unused_cache
    steps = settings['steps']
    optimizer = torch.optim.AdamW(model.parameters(), lr=settings['learning_rate'], weight_decay=settings['weight_decay'])
    warmup = round(steps * settings['warmup_ratio'])
    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lambda n: lr_multiplier(n, steps, warmup, settings['scheduler']))
    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else tokenizer.eos_token_id
    if pad_id is None:
        raise ValueError('The tokenizer needs a pad or EOS token for batching')
    best_loss = float('inf'); best_step = None; latest_loss = None; latest_step = None
    checkpoint_count=0
    patience_best = float('inf'); stale_validations = 0; stopped_early = False
    patience = settings.get('early_stopping_patience', 0)
    min_delta = settings.get('early_stopping_min_delta', 0.0)
    auto_batch = settings.get('auto_batch_size', False)
    microbatch_size = settings['batch_size']
    model.train()
    for step, microbatches in enumerate(batches(encoded['train'], settings, settings['seed']), 1):
        group = [example for batch in microbatches for example in batch]
        total_targets = sum(sum(token != -100 for token in labels) for _,labels in group)
        if not total_targets:
            raise ValueError('Training batch has no assistant target tokens')
        cpu_rng = torch.get_rng_state() if auto_batch else None
        api = torch.cuda if device == 'cuda' else getattr(torch,'xpu',None) if device == 'xpu' else None
        gpu_rng = api.get_rng_state() if auto_batch and api is not None else None
        def backward_group(size):
            step_loss = 0.0
            for offset in range(0,len(group),size):
                batch=group[offset:offset+size]
                # Reuse a small set of padded shapes to reduce allocator fragmentation.
                width=min(job.get('max_seq_length', MAX_TOKENS), ((max(len(tokens) for tokens,_ in batch)+63)//64)*64)
                ids=torch.full((len(batch),width),pad_id,dtype=torch.long,device=device)
                targets=torch.full((len(batch),width),-100,dtype=torch.long,device=device)
                mask=torch.zeros((len(batch),width),dtype=torch.long,device=device)
                count=0
                for index,(tokens,labels) in enumerate(batch):
                    ids[index,:len(tokens)]=torch.tensor(tokens,device=device)
                    targets[index,:len(labels)]=torch.tensor(labels,device=device)
                    mask[index,:len(tokens)]=1
                    count+=sum(token != -100 for token in labels)
                loss=model(input_ids=ids,attention_mask=mask,labels=targets).loss
                if not torch.isfinite(loss): raise RuntimeError('Training loss is non-finite')
                weight=count/total_targets
                (loss*weight).backward()
                step_loss+=loss.item()*weight
            # Apply once per optimizer step, not once per microbatch.
            add_adapter_penalty(torch, model, settings.get('l1_regularization', 0), settings.get('l2_regularization', 0))
            return step_loss
        while True:
            optimizer.zero_grad(set_to_none=True)
            retry = False
            try:
                step_loss = backward_group(microbatch_size)
            except torch.OutOfMemoryError:
                if not auto_batch or microbatch_size <= 1:
                    raise
                microbatch_size=max(1,microbatch_size//2)
                retry=True
            if not retry: break
            optimizer.zero_grad(set_to_none=True)
            gc.collect()
            if api is not None:
                api.empty_cache()
                api.set_rng_state(gpu_rng)
            torch.set_rng_state(cpu_rng)
            print(json.dumps({'event':'batch_size_reduced','step':step,'batch_size':microbatch_size,'effective_batch_size':len(group),'message':'Retrying the current optimizer step'}),flush=True)
        torch.nn.utils.clip_grad_norm_(model.parameters(),1.0)
        lr_used=optimizer.param_groups[0]['lr']
        optimizer.step(); scheduler.step()
        released=release_unused_cache(device,step)
        print(json.dumps({'step':step,'loss':round(step_loss,5),'learning_rate':lr_used,'microbatch_size':microbatch_size,'gpu_cache_released':released,**memory_metrics(device)}),flush=True)
        if step % settings['eval_interval']==0 or step==steps:
            print(json.dumps({'event':'phase','phase':'validating'}),flush=True)
            latest_loss=evaluate(torch,model,encoded['valid'],device)
            latest_step=step
            if latest_loss < best_loss:
                best_loss=latest_loss; best_step=step
            if latest_loss < patience_best - min_delta:
                patience_best=latest_loss; stale_validations=0
            else:
                stale_validations+=1
            print(json.dumps({'event':'phase','phase':'saving_checkpoint'}),flush=True)
            model.save_pretrained(output/f'checkpoint-{step}',safe_serialization=True)
            state={'best_step':best_step,'latest_step':latest_step,'best_validation_loss':best_loss,
                   'latest_validation_loss':latest_loss,'policy':settings['checkpoint_policy']}
            tmp=output/'checkpoint-state.json.tmp'; tmp.write_text(json.dumps(state)); os.replace(tmp,output/'checkpoint-state.json')
            checkpoint_count+=1
            graph_config=job.get('checkpoint_validation')
            if graph_config and (checkpoint_count % graph_config['every']==0 or step==steps or (patience and stale_validations >= patience and step < steps)):
                try:
                    from checkpoint_validation import run_checkpoint
                    graph_event=run_checkpoint(torch,model,tokenizer,job,device,step)
                except Exception as exc:
                    model.train()
                    graph_event={'event':'validator_checkpoint','step':step,'error':f'Checkpoint graph check unavailable ({type(exc).__name__})'}
                if graph_event:print(json.dumps(graph_event,ensure_ascii=False),flush=True)
            print(json.dumps({'event':'checkpoint','step':step,'validation_loss':latest_loss,'best_step':best_step,'best_validation_loss':best_loss}),flush=True)
            if patience and stale_validations >= patience and step < steps:
                stopped_early=True
                print(json.dumps({'event':'early_stopping','step':step,'best_step':best_step,'validation_loss':latest_loss,'patience':patience}),flush=True)
                break
            model.train()
    if (latest_step != steps and not stopped_early) or best_step is None:
        raise RuntimeError('Training did not complete its planned optimizer steps')
    selected=best_step if settings['checkpoint_policy']=='best_latest' or stopped_early else latest_step
    print(json.dumps({'event':'phase','phase':'saving_adapter'}),flush=True)
    shutil.copytree(output/f'checkpoint-{selected}',output/'adapter')
    selected_loss=best_loss if selected==best_step else latest_loss
    write_manifest(output,job,settings,selected_loss,
                   best_step=best_step,best_validation_loss=best_loss,latest_step=latest_step,
                   latest_validation_loss=latest_loss,selected_checkpoint=selected,completed_steps=latest_step,stopped_early=stopped_early,final_microbatch_size=microbatch_size)
    print(json.dumps({'status':'completed','validation_loss':selected_loss,'stopped_early':stopped_early,'completed_steps':latest_step,
                      'best_step':best_step,'best_validation_loss':best_loss,'latest_step':latest_step}),flush=True)



if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit('usage: train.py JOB_JSON NEW_OUTPUT_DIRECTORY')
    train(sys.argv[1], sys.argv[2])
