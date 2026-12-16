"""Validate explicitly requested advanced training settings."""
import math


def advanced_options(config, training_examples):
    version=config.get('settings_version')
    if version is None or (type(version) is int and version == 1):
        return None
    if type(version) is not int or version != 2:
        raise ValueError('Unsupported training settings version')
    def integer(name, default, low, high):
        value = config.get(name, default)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f'{name.replace("_", " ").capitalize()} must be between {low} and {high}')
        return value
    def number(name, default, low, high):
        value = config.get(name, default)
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f'{name.replace("_", " ").capitalize()} must be between {low} and {high}')
        return float(value)
    mode = config.get('budget_mode', 'steps')
    if mode not in ('steps', 'epochs'):
        raise ValueError('Choose steps or epochs')
    batch = integer('batch_size', 1, 1, 8)
    accumulation = integer('gradient_accumulation_steps', 1, 1, 32)
    epochs = integer('epochs', 3, 1, 100)
    steps = integer('steps', 10, 1, 10000)
    if mode == 'epochs':
        if type(training_examples) is not int or training_examples < 1:
            raise ValueError('The snapshot has no training examples')
        steps = epochs * math.ceil(training_examples / (batch * accumulation))
        if steps > 10000:
            raise ValueError('Epochs and batch settings exceed the 10000-step limit')
    scheduler = config.get('scheduler', 'constant')
    if scheduler not in ('constant', 'linear', 'cosine'):
        raise ValueError('Choose a valid learning-rate schedule')
    policy = config.get('checkpoint_policy', 'best_latest')
    if policy not in ('best_latest', 'all'):
        raise ValueError('Choose a valid checkpoint policy')
    return {'settings_version':2, 'budget_mode':mode, 'batch_size':batch,
            'gradient_accumulation_steps':accumulation, 'epochs':epochs, 'steps':steps,
            'lora_alpha':integer('lora_alpha', 16, 1, 256),
            'lora_dropout':number('lora_dropout', .05, 0, .5),
            'weight_decay':number('weight_decay', .01, 0, 1),
            'scheduler':scheduler, 'warmup_ratio':number('warmup_ratio', 0, 0, .5),
            'eval_interval':integer('eval_interval', 60, 1, 10000), 'checkpoint_policy':policy}
