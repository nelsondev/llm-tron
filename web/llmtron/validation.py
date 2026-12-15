"""Schema validation and generic cross-split isolation for saved datasets."""
import difflib
import json
import re
from jsonschema import Draft202012Validator, SchemaError


def validate_label(value, schema):
    try:
        Draft202012Validator.check_schema(schema)
        errors = sorted(Draft202012Validator(schema).iter_errors(value), key=lambda e: list(map(str, e.absolute_path)))
    except SchemaError as exc:
        raise ValueError(f'Invalid output schema: {exc.message}') from exc
    if errors:
        raise ValueError(f'Output does not match its schema: {errors[0].message}')
    return value


def cross_split_warnings(examples, heldout):
    """Flag matching groups, exact inputs and very similar text across splits.

    Similarity is a conservative heuristic and does not prove independence.
    """
    rows = []
    for row in examples:
        rows.append((str(row['id']), row['original_split'], row['input'], row.get('group_key', '')))
    for row in heldout:
        source = json.loads(row.get('source_record') or '{}')
        rows.append((str(row['source_id']), 'test', row['input'], source.get('group_id', '')))
    normalized = [(identifier, split, re.sub(r'\s+', ' ', text.casefold()).strip(), group) for identifier, split, text, group in rows]
    warnings = []
    for i, (a_id, a_split, a_text, a_group) in enumerate(normalized):
        for b_id, b_split, b_text, b_group in normalized[i + 1:]:
            if a_split == b_split:
                continue
            duplicate = bool(a_group and a_group == b_group) or bool(a_text and a_text == b_text)
            if not duplicate and a_text and b_text and min(len(a_text), len(b_text)) >= 30 and min(len(a_text),len(b_text)) / max(len(a_text),len(b_text)) >= .97:
                matcher = difflib.SequenceMatcher(None, a_text[:4000], b_text[:4000], autojunk=False)
                duplicate = matcher.quick_ratio() >= .97 and matcher.ratio() >= .97
            if duplicate:
                warnings.append((a_id, b_id))
    return warnings
