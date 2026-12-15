"""Bounded public Hugging Face model lookup, without model downloads."""
import json
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def search_models(query, opener=urlopen):
    if not isinstance(query, str) or not 2 <= len(query.strip()) <= 100:
        raise ValueError('Enter between 2 and 100 characters')
    params = urlencode({'search':query.strip(), 'filter':'text-generation', 'sort':'downloads', 'direction':'-1', 'limit':'12', 'full':'true'})
    request = Request('https://huggingface.co/api/models?' + params, headers={'Accept':'application/json','User-Agent':'LLM-Tron-model-search/1.0'})
    with opener(request, timeout=8) as response:
        content=response.read(1024*1024+1)
    if len(content)>1024*1024:
        raise ValueError('Model catalog response was too large')
    data=json.loads(content)
    if not isinstance(data,list):
        raise ValueError('Unexpected model catalog response')
    result=[]
    for item in data[:12]:
        if not isinstance(item,dict): continue
        model=item.get('id') or item.get('modelId'); revision=item.get('sha')
        if not isinstance(model,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*',model): continue
        if not isinstance(revision,str) or not re.fullmatch(r'[0-9a-f]{40}',revision): continue
        result.append({'id':model,'revision':revision,'downloads':item.get('downloads') if type(item.get('downloads')) is int else None,'gated':bool(item.get('gated'))})
    return result
