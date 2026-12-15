"""Yumtron review helpers; no access to the original files or production DB."""
import difflib
import json
import re


def _normal(value):
    return re.sub(r'[^a-z0-9]+', ' ', value.lower()).strip()


def cross_split_warnings(examples, heldout):
    """Detect likely cross-split duplicates; this heuristic is not exhaustive."""
    rows = []
    for row in examples:
        try:
            item = json.loads(row['input'])
        except (ValueError, TypeError):
            raise ValueError('A working example no longer contains valid recipe input JSON')
        rows.append((str(row['id']), row['original_split'], item, row.get('group_key', '')))
    for row in heldout:
        source = json.loads(row['source_record']) if row.get('source_record') else {}
        rows.append((row['source_id'], 'test', json.loads(row['input']), source.get('group_id', '')))
    prepared = []
    for identifier, split, item, group in rows:
        if not isinstance(item, dict) or not isinstance(item.get('name'), str) or not isinstance(item.get('ingredients'), list):
            raise ValueError('Every recipe needs a name and ingredient list')
        name = _normal(item['name'])
        ingredients = {_normal(x['name']) for x in item['ingredients'] if isinstance(x, dict) and isinstance(x.get('name'), str) and x['name'].strip()}
        prepared.append((identifier, split, name, ingredients, group))
    warnings = []
    for i, (a_id, a_split, a_name, a_ing, a_group) in enumerate(prepared):
        for b_id, b_split, b_name, b_ing, b_group in prepared[i + 1:]:
            if a_split == b_split:
                continue
            if a_group and a_group == b_group:
                warnings.append((a_id, b_id))
                continue
            if not a_name or not b_name or not a_ing or not b_ing:
                continue
            if len(a_ing) >= 2 and a_ing == b_ing:
                warnings.append((a_id, b_id))
                continue
            if a_name[0] != b_name[0] or difflib.SequenceMatcher(None, a_name, b_name).ratio() < .85:
                continue
            if len(a_ing & b_ing) / len(a_ing | b_ing) >= .7:
                warnings.append((a_id, b_id))
    return warnings


def validate_human_label(input_json, label, schema):
    recipe = json.loads(input_json)
    if not isinstance(label, dict) or set(label) != {'recipe_type', 'tags', 'ingredients'}:
        raise ValueError('Expected recipe_type, tags and ingredients only')
    props = schema['properties']
    if label['recipe_type'] not in props['recipe_type']['enum']:
        raise ValueError('Invalid recipe type')
    tags = label['tags']
    if not isinstance(tags, list) or len(tags) > 20 or any(not isinstance(t, str) or t not in props['tags']['items']['enum'] for t in tags) or len(set(tags)) != len(tags):
        raise ValueError('Tags must be unique allowed values, at most 20')
    ingredients = label['ingredients']
    if not isinstance(ingredients, list) or len(ingredients) != len(recipe['ingredients']):
        raise ValueError('Provide one group for every ingredient')
    for index, entry in enumerate(ingredients):
        if not isinstance(entry, dict) or set(entry) != {'index', 'group'} or type(entry['index']) is not int or entry['index'] != index or entry['group'] not in props['ingredients']['items']['properties']['group']['enum']:
            raise ValueError('Ingredient indices must be in order with allowed groups')
    return label
