"""Prepare conservative source-text candidates; never change Yumtron source files."""
import collections
import difflib
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT=Path('/home/nelr/yumtron-finetune-data')
REV='86102603bac07d79b94bc35cba5b50346798cc09'
def read(name):
    with (ROOT/name).open() as f: return [json.loads(line) for line in f if line.strip()]
def canon(obj): return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def norm(value): return ' '.join(re.findall(r'\w+',unicodedata.normalize('NFKC',str(value or '')).casefold()))
def features(recipe):
    name=norm(recipe.get('name')); title=set(name.split())
    ingredients=frozenset(norm(x.get('name')) for x in recipe.get('ingredients',[]) if isinstance(x,dict) and norm(x.get('name')))
    return (name,title,ingredients)
def similar(a,b):
    an,at,ai=a;bn,bt,bi=b
    if an and an==bn: return True
    if len(ai)>=2 and ai==bi: return True
    if not an or not bn or not ai or not bi: return False
    name_overlap=len(at&bt)/len(at|bt) if at|bt else 0
    ing_overlap=len(ai&bi)/len(ai|bi) if ai|bi else 0
    return (len(at)>=2 and len(bt)>=2 and name_overlap>=.8 and ing_overlap>=.5) or (ing_overlap>=.7 and difflib.SequenceMatcher(None,an,bn).ratio()>=.85)

assignments=read('assignments.jsonl'); quarantine=read('sources/saved-quarantine.jsonl')
reserved=[features(x['input']) for x in assignments+quarantine]
used_ids={x['id'] for x in assignments}; source_saved={str((x.get('metadata') or {}).get('source_id') or '').removeprefix('airon:') for x in read('sources/saved-export.jsonl')}
index={x['id']:x for x in read('sources/corpus/recipes.jsonl')}; english=read('sources/corpus/en.jsonl'); counts=collections.Counter(); accepted=[]; seen_features=[]
for text in sorted(english,key=lambda x:str(x.get('id',''))):
    sid=text.get('id');rid='orc:'+str(sid)
    if rid in used_ids: counts['already_assigned']+=1;continue
    if sid in source_saved: counts['same_source_as_saved']+=1;continue
    meta=index.get(sid); ingredients=text.get('ingredients'); amounts=meta.get('ingredients') if meta else None
    provenance=meta.get('provenance') if meta else None; steps=text.get('steps'); summary=text.get('summary')
    if not isinstance(sid,str) or not isinstance(meta,dict) or not isinstance(ingredients,list) or not isinstance(amounts,list) or len(ingredients)!=len(amounts) or not ingredients or any(not isinstance(x,dict) or not isinstance(x.get('name'),str) or not x['name'].strip() for x in ingredients) or not isinstance(text.get('name'),str) or not text['name'].strip() or not isinstance(summary,str) or not summary.strip() or not isinstance(steps,list) or len(steps)<2 or any(not isinstance(x,str) or not x.strip() for x in steps) or not isinstance(provenance,dict) or not all(provenance.get(k) for k in ('url','history_url','revision','attribution','license')):
        counts['incomplete_or_missing_provenance']+=1;continue
    recipe={'name':text['name'],'ingredients':[{'name':i['name'],'note':i.get('note'),'measure':q} for i,q in zip(ingredients,amounts)],'instructions':steps,'area':meta.get('cuisine'),'category':meta.get('category'),'dish_type':meta.get('dish_type')}
    feat=features(recipe)
    if any(similar(feat,old) for old in reserved):counts['potential_match_to_frozen_or_quarantined']+=1;continue
    if any(similar(feat,old) for old in seen_features):counts['potential_match_to_new_candidate']+=1;continue
    seen_features.append(feat)
    src={'origin':'open-recipe-corpus','id':sid,'corpus_revision':REV,'recipe':provenance,'machine_translated':text.get('machine_translated'),'translated_from':text.get('translated_from')}
    record={'id':rid,'split':'train','group_id':rid,'input':recipe,'content_hash':hashlib.sha256(canon(recipe).encode()).hexdigest(),'provenance':src,'derived_label_origin':'imported'}
    accepted.append({'id':rid,'recipe':recipe,'summary':summary,'steps':steps,'record':record})
counts['accepted']=len(accepted)
json.dump({'counts':dict(counts),'examples':accepted},sys.stdout,ensure_ascii=False)
