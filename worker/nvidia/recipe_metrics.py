"""Metrics against model-labeled validation examples, not human ground truth."""
import json


def score_prediction(reference_text, output_text):
    target = json.loads(reference_text)
    try:
        prediction = json.loads(output_text)
        valid_json = True
    except (ValueError, TypeError):
        prediction = None
        valid_json = False
    result = {'valid_json': valid_json, 'recipe_type_match': False,
              'ingredient_correct': 0, 'ingredient_total': len(target.get('ingredients', [])),
              'tag_true_positive': 0, 'tag_predicted': 0, 'tag_expected': len(set(target.get('tags', [])))}
    if not isinstance(prediction, dict):
        return result
    result['recipe_type_match'] = prediction.get('recipe_type') == target.get('recipe_type')
    ingredients = prediction.get('ingredients')
    if isinstance(ingredients, list):
        positions = {}
        for item in ingredients:
            if isinstance(item, dict) and type(item.get('index')) is int and isinstance(item.get('group'), str):
                positions.setdefault(item['index'], []).append(item['group'])
        for expected in target.get('ingredients', []):
            values = positions.get(expected['index'], [])
            if len(values) == 1 and values[0] == expected['group']:
                result['ingredient_correct'] += 1
    tags = prediction.get('tags')
    if isinstance(tags, list) and all(isinstance(t, str) for t in tags):
        predicted = set(tags)
        expected = set(target.get('tags', []))
        result['tag_true_positive'] = len(predicted & expected)
        result['tag_predicted'] = len(predicted)
    return result


def aggregate(results):
    keys = ('valid_json', 'recipe_type_match', 'ingredient_correct', 'ingredient_total', 'tag_true_positive', 'tag_predicted', 'tag_expected')
    result = {'examples': len(results), **{key: sum(item[key] for item in results) for key in keys}}
    result['tag_precision'] = result['tag_true_positive'] / result['tag_predicted'] if result['tag_predicted'] else None
    result['tag_recall'] = result['tag_true_positive'] / result['tag_expected'] if result['tag_expected'] else None
    return result
