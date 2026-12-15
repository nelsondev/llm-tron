"""Read-only preparation of the frozen Yumtron dataset for LLM-Tron.

Writes a private local payload. Never modifies source files or contacts services.
"""
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path('/home/nelr/yumtron-finetune-data')
BRIEF = Path('/home/nelr/yumtron-finetune-brief')


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def rows(path):
    with path.open(encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]


def filehash(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def prepare(output):
    schema = json.loads((BRIEF / 'label-schema.json').read_text())
    sources = {split: rows(ROOT / 'records' / (split + '.jsonl')) for split in ('train', 'valid', 'test-unlabeled')}
    assignments = {r['id']: r for r in rows(ROOT / 'assignments.jsonl')}
    all_ids = set()
    system_prompt = None
    for split in ('train', 'valid'):
        mlx = rows(ROOT / 'mlx' / (split + '.jsonl'))
        mapping = rows(ROOT / 'mlx' / (split + '-mapping.jsonl'))
        if len(mlx) != len(sources[split]) or len(mapping) != len(mlx):
            raise ValueError('MLX and source record counts differ')
        for index, (record, sample, mapped) in enumerate(zip(sources[split], mlx, mapping), 1):
            messages = sample['messages']
            if len(messages) != 3 or [x['role'] for x in messages] != ['system', 'user', 'assistant']:
                raise ValueError('Unexpected MLX message format')
            if system_prompt is None:
                system_prompt = messages[0]['content']
            if messages[0]['content'] != system_prompt or mapped['line'] != index or mapped['id'] != record['id'] or mapped['content_hash'] != record['content_hash']:
                raise ValueError('Prompt or source mapping mismatch')
            if json.loads(messages[1]['content']) != record['input'] or json.loads(messages[2]['content']) != record['target']:
                raise ValueError('MLX messages do not match source')
    for name, records in sources.items():
        split = 'test' if name == 'test-unlabeled' else name
        for r in records:
            if r['id'] in all_ids or r['split'] != split or r['id'] not in assignments:
                raise ValueError('Duplicate, missing or unexpected source assignment')
            source = assignments[r['id']]
            h = hashlib.sha256(canonical(r['input']).encode()).hexdigest()
            if h != r['content_hash'] or any(r[k] != source[k] for k in ('content_hash', 'group_id', 'input', 'split', 'provenance')):
                raise ValueError('Source assignment or hash mismatch')
            if split in ('train', 'valid') and (r['label_provenance'].get('method') != 'model-generated' or r['label_provenance'].get('human_reviewed') is not False):
                raise ValueError('Unexpected label provenance: inspect before importing')
            if split == 'test' and 'target' in r:
                raise ValueError('Unexpected test target')
            all_ids.add(r['id'])
    if set(assignments) != all_ids:
        raise ValueError('Assignments and records do not have identical IDs')
    groups = {}
    for records in sources.values():
        for r in records:
            groups.setdefault(r['group_id'], set()).add(r['split'])
    if any(len(splits) != 1 for splits in groups.values()):
        raise ValueError('A source group crosses splits')
    files = ['assignments.jsonl', 'records/train.jsonl', 'records/valid.jsonl', 'records/test-unlabeled.jsonl', 'mlx/train.jsonl', 'mlx/valid.jsonl', 'reports/duplicate-flags.jsonl', 'manifest.json']
    hashes = {name: filehash(ROOT / name) for name in files}
    hashes['label-schema.json'] = filehash(BRIEF / 'label-schema.json')
    hashes['LABELING_GUIDE.md'] = filehash(BRIEF / 'LABELING_GUIDE.md')
    qwen_adapter = ROOT / 'experiments/qwen3-1.7b-full/best-adapter/adapters.safetensors'
    qwen_hash = filehash(qwen_adapter)
    if qwen_hash != 'b35d4bbf6a98b19c2438e5ff8b30a30b2bcf087f3abd44e1e96cc0f416702d7f':
        raise ValueError('Qwen adapter hash does not match experiment documentation')
    details = {
        'purpose': 'Classify recipe type, evidence-supported tags, and one group per ingredient without rewriting the recipe.',
        'warnings': [
            'All 904 train and validation targets are model-generated candidates, not human-reviewed ground truth.',
            'All 904 candidate targets passed checks for allowed recipe types, tags, ingredient groups and ordered ingredient indices; these checks do not establish label accuracy.',
            'At import, all 101 held-out test recipes were unlabeled. No independent accuracy result is available.',
            'Original frozen splits are preserved. Exact group isolation and a conservative cross-split similarity screen passed; the screen is not exhaustive and duplicate flags have not been independently reviewed.',
            '183 source records are quarantined for rights review and were not imported.',
            'The current NVIDIA trainer cannot preserve this task’s system prompt and has a 512-token limit; training this project is disabled until a compatible trainer is verified.'
        ],
        'source_hashes': hashes,
        'duplicate_flags': rows(ROOT / 'reports/duplicate-flags.jsonl'),
        'experiments': [
            {'name': 'Qwen3 1.7B full QLoRA', 'base': 'mlx-community/Qwen3-1.7B-4bit', 'revision': '3b1b1768f8f8cf8351c712464f906e86c2b8269e', 'status': 'Completed; 1608 updates; selected validation loss 0.085. Comparison used 30 model-labeled validation examples also used for checkpoint selection, not an independent test.', 'comparison': 'On 30 model-labeled validation examples: base 28/30 parseable, type 17/30, ingredient groups 99/256; 80-step pilot 30/30, 19/30, 129/256; full adapter 30/30, 23/30, 192/256. These examples overlap checkpoint selection and are not independent ground truth.', 'artifact': 'Verified local MLX adapter at /home/nelr/yumtron-finetune-data/experiments/qwen3-1.7b-full/best-adapter/adapters.safetensors; SHA-256 ' + qwen_hash + '. Not imported; not compatible with the current NVIDIA preset without a verified conversion.'},
            {'name': 'SmolVLM2 2.2B LoRA', 'base': 'SmolVLM2 2.2B; local MLX-VLM model_type smolvlm', 'revision': '844516024a1c4400d34489b89ee067d794e432ed (download log; repository identifier not verified)', 'status': 'Completed 1608 updates; final validation loss 0.03047 on 10 model-labeled validation examples. Training log reports zero vision tokens; this is text-only training, not an image capability result.', 'comparison': 'Eight model-labeled validation examples: 8/8 valid, 4/8 type match, 75/81 ingredient-group matches, and 7/13 reference tags matched. No independently human-reviewed test; this is not a vision evaluation.', 'artifact': 'Verified on Mac at ~/yumtron-smolvlm2-trial/adapter.safetensors; SHA-256 09c662c02a05d1601629b412cd6a5df993415297d4c46f7e7f906bfcda243d24. Not imported; MLX-VLM adapter compatibility with the NVIDIA worker is unverified.'}
        ],
        'evaluation': 'At import, the 101 held-out recipes had no independent human labels. Create labels in the held-out review section without consulting model predictions. Evaluation comparison is not yet implemented.'
    }
    result = {'name': 'Yumtron Recipe Understanding', 'prompt': system_prompt, 'schema': schema, 'details': details, 'records': sources}
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, separators=(',', ':'))
    print('Prepared copied payload:', len(sources['train']), 'train,', len(sources['valid']), 'validation,', len(sources['test-unlabeled']), 'unlabeled held-out')
    for name in files:
        if filehash(ROOT / name) != hashes[name]:
            raise RuntimeError('Source changed during preparation: ' + name)
    print('Source hashes unchanged during preparation')


if __name__ == '__main__':
    prepare(sys.argv[1])
