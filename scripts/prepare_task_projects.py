"""Read frozen Yumtron files and produce an import payload, without changing them."""
import json
import sys
from pathlib import Path

root = Path('/home/nelr/yumtron-finetune-data')
def read(path):
    with (root / path).open() as stream:
        return [json.loads(line) for line in stream if line.strip()]
records = {name: read('records/' + name + '.jsonl') for name in ('train', 'valid', 'test-unlabeled')}
english = {row['id']: row for row in read('sources/corpus/en.jsonl')}
projects = []
tasks = [
    ('Yumtron Recipe Categorization', 'Choose exactly one recipe type: Main dish, Soup & stew, Salad, Side dish, Breakfast, Snack, Sandwich & wrap, Pasta & noodles, Rice dish, Dessert, or Other. Return only the selected type, with no JSON or extra explanation.', 'category'),
    ('Yumtron Recipe Descriptions', 'Write a concise description of the supplied recipe. Return only the description.', 'description'),
    ('Yumtron Recipe Step Formatting', 'Organize the supplied cooking instructions into numbered steps. Preserve the original meaning and details. Return only the numbered steps.', 'steps'),
]
for name, prompt, kind in tasks:
    items=[]
    for split in ('train','valid'):
        for row in records[split]:
            recipe=dict(row['input']); source=english.get(row.get('provenance',{}).get('id')) if row.get('provenance',{}).get('origin')=='open-recipe-corpus' else None
            if kind=='category':
                target=row['target']['recipe_type']; origin='model-assisted'; source_note='Derived from the original model-generated recipe type; not human-reviewed.'
            elif kind=='description':
                if not source or not isinstance(source.get('summary'),str) or not source['summary'].strip(): continue
                target=source['summary']; origin='imported'; source_note='Source corpus English summary; machine translated from Polish; human review not established.'
            else:
                if not source or source.get('steps')!=recipe.get('instructions') or not isinstance(source.get('steps'),list) or len(source['steps'])<2 or any(not isinstance(x,str) or not x.strip() for x in source['steps']): continue
                steps=source['steps']; recipe['instructions']='\n\n'.join(steps); target='\n'.join(f'{i}. {step}' for i,step in enumerate(steps,1)); origin='imported'; source_note='Synthetic formatting example: paragraphs and numbered targets are constructed from the same existing machine-translated source steps; no independent rewrite pair.'
            record={**row, 'derived_label_origin':origin, 'derivation':source_note}
            items.append({'source_id':row['id'],'split':split,'group_id':row['group_id'],'input':recipe,'output':target,'origin':origin,'record':record})
    projects.append({'name':name,'kind':kind,'prompt':prompt,'items':items})
json.dump({'projects':projects,'heldout':records['test-unlabeled']},sys.stdout,ensure_ascii=False)
