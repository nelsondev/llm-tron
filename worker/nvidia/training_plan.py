"""Planning and validation for explicit advanced training configurations."""
import math
import random


def validate(settings, train_count):
    def integer(key, low, high):
        value=settings.get(key)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f'Invalid {key}')
        return value
    def number(key, low, high):
        value=settings.get(key)
        if type(value) not in (float, int) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f'Invalid {key}')
        return value
    if settings.get('settings_version') != 2:
        raise ValueError('Invalid training settings version')
    batch=integer('batch_size', 1, 8); accumulation=integer('gradient_accumulation_steps', 1, 32)
    epochs=integer('epochs', 1, 100); steps=integer('steps', 1, 10000)
    integer('lora_alpha', 1, 256); integer('eval_interval', 1, 10000)
    if 'early_stopping_patience' in settings: integer('early_stopping_patience',0,20)
    if 'early_stopping_min_delta' in settings: number('early_stopping_min_delta',0,1)
    if 'auto_batch_size' in settings and type(settings['auto_batch_size']) is not bool: raise ValueError('Invalid auto_batch_size')
    if 'auto_sequence_length' in settings and type(settings['auto_sequence_length']) is not bool: raise ValueError('Invalid auto_sequence_length')
    if settings.get('attention_implementation','sdpa') not in ('auto','eager','sdpa'): raise ValueError('Invalid attention implementation')
    if 'l1_regularization' in settings: number('l1_regularization',0,.1)
    if 'l2_regularization' in settings: number('l2_regularization',0,.1)
    number('lora_dropout', 0, .5); number('warmup_ratio', 0, .5); number('weight_decay', 0, 1)
    if settings.get('scheduler') not in ('constant', 'linear', 'cosine'):
        raise ValueError('Invalid scheduler')
    if settings.get('checkpoint_policy') not in ('best_latest', 'all'):
        raise ValueError('Invalid checkpoint policy')
    mode=settings.get('budget_mode')
    if mode not in ('steps', 'epochs'):
        raise ValueError('Invalid training budget')
    if train_count < 1:
        raise ValueError('No training examples')
    if mode == 'epochs' and steps != epochs * math.ceil(train_count/(batch*accumulation)):
        raise ValueError('Epoch count does not match the frozen dataset and batch settings')


def batches(rows, settings, seed):
    """Yield optimizer batches split into microbatches, with no epoch spillover."""
    rng=random.Random(seed)
    size=settings['batch_size']; effective=size*settings['gradient_accumulation_steps']
    if settings['budget_mode']=='epochs':
        for _ in range(settings['epochs']):
            order=list(rows); rng.shuffle(order)
            for i in range(0,len(order),effective):
                group=order[i:i+effective]
                yield [group[j:j+size] for j in range(0,len(group),size)]
    else:
        for _ in range(settings['steps']):
            yield [[rng.choice(rows) for _ in range(size)] for _ in range(settings['gradient_accumulation_steps'])]


def lr_multiplier(step, total, warmup, schedule):
    if warmup and step < warmup:
        return (step+1)/warmup
    if schedule=='constant': return 1.0
    progress=min(1.0,max(0.0,(step-warmup)/max(1,total-warmup)))
    return 1.0-progress if schedule=='linear' else .5*(1+math.cos(math.pi*progress))
