"""GPU model verification, playground and validation inference worker."""
import json, sys
from pathlib import Path


def main(job_path, result_path):
    import torch
    from device import device_name, peak_memory
    from transformers import AutoTokenizer, AutoModelForCausalLM
    from peft import PeftModel
    from recipe_metrics import aggregate, score_prediction
    job=json.loads(Path(job_path).read_text()); p=job['payload']; kind=job['kind']
    device=device_name()
    tokenizer=AutoTokenizer.from_pretrained(p['model'],revision=p['revision'],trust_remote_code=False)
    model=AutoModelForCausalLM.from_pretrained(p['model'],revision=p['revision'],torch_dtype=torch.float16,attn_implementation='sdpa',trust_remote_code=False,use_safetensors=True).to(device).eval()
    adapter=p.get('adapter_path')
    if adapter: model=PeftModel.from_pretrained(model,adapter).eval()
    def generate(text):
        messages=([{'role':'system','content':p['system_prompt']}] if p.get('system_prompt') else [])+[{'role':'user','content':text}]
        ids=tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,return_tensors='pt').to(device)
        limit=min(getattr(model.config,'max_position_embeddings',4096),4096)
        if ids.shape[-1]+256>limit: raise ValueError(f'Input uses {ids.shape[-1]} tokens; exceeds available context {limit-256}. No truncation performed')
        with torch.inference_mode(): out=model.generate(ids,attention_mask=torch.ones_like(ids),max_new_tokens=256,do_sample=False,pad_token_id=tokenizer.eos_token_id)
        tail=out[0,ids.shape[-1]:]
        return {'output':tokenizer.decode(tail,skip_special_tokens=True),'generation_limit_reached':len(tail)>=256 and int(tail[-1])!=tokenizer.eos_token_id,'input_tokens':ids.shape[-1]}
    if kind=='model_check':
        p['system_prompt']=''; result={'probe':generate('Reply with a short greeting.'),'gpu_memory_bytes':peak_memory()}
    elif kind=='playground': result=generate(p['input'])
    elif kind=='evaluation':
        examples=[]
        for index,item in enumerate(p['examples'],1):
            value=generate(item['input']); metrics=score_prediction(item['output'],value['output']) if p.get('recipe_metrics') else {'exact_match':value['output'].strip()==item['output'].strip()}; value.update(example_id=item['id'],input=item['input'],reference=item['output'],metrics=metrics); examples.append(value)
            print('LLM_TRON_PROGRESS '+json.dumps({'completed':index,'total':len(p['examples'])}),flush=True)
        summary=aggregate([v['metrics'] for v in examples]) if p.get('recipe_metrics') else {'examples':len(examples),'exact_match':sum(v['metrics']['exact_match'] for v in examples)}
        result={'split':'validation; labels may be model-generated','version_id':p['version_id'],'aggregate':summary,'examples':examples}
    else: raise ValueError('Unknown task')
    Path(result_path).write_text(json.dumps(result,ensure_ascii=False))

if __name__=='__main__': main(sys.argv[1],sys.argv[2])
