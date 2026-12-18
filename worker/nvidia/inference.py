"""GPU model verification, playground and validation inference worker."""
import json, sys
from pathlib import Path


def evaluate_examples(payload, model, generate):
    examples=[]
    compare=bool(payload.get('compare_base'))
    if compare and not payload.get('adapter_path'): raise ValueError('A comparison requires an adapter')
    total=len(payload['examples'])*(2 if compare else 1)
    print('LLM_TRON_PROGRESS '+json.dumps({'completed':0,'total':total,'phase':'base' if compare else 'adapter'}),flush=True)
    for index,item in enumerate(payload['examples'],1):
        if compare:
            with model.disable_adapter(): base=generate(item['input'])
            base['metrics']={'exact_match':base['output'].strip()==item['output'].strip()}
            print('LLM_TRON_PROGRESS '+json.dumps({'completed':index*2-1,'total':total,'phase':'base'}),flush=True)
        value=generate(item['input']); metrics={'exact_match':value['output'].strip()==item['output'].strip()}; value.update(example_id=item['id'],input=item['input'],reference=item['output'],metrics=metrics); examples.append(value)
        if compare: value['base']=base
        print('LLM_TRON_PROGRESS '+json.dumps({'completed':index*(2 if compare else 1),'total':total,'phase':'adapter' if compare else 'base'}),flush=True)
    summary={'examples':len(examples),'exact_match':sum(v['metrics']['exact_match'] for v in examples)}
    result={'split':'validation','version_id':payload['version_id'],'generation_settings':{'max_new_tokens':256,'do_sample':False},'aggregate':summary,'examples':examples}
    if compare: result['base_aggregate']={'examples':len(examples),'exact_match':sum(v['base']['metrics']['exact_match'] for v in examples)}
    return result


def main(job_path, result_path):
    import torch
    from device import device_name, peak_memory, model_dtype
    from transformers import AutoTokenizer, AutoModelForCausalLM, AutoConfig, TextIteratorStreamer
    from peft import PeftModel
    job=json.loads(Path(job_path).read_text()); p=job['payload']; kind=job['kind']
    device=device_name()
    print('LLM_TRON_PROGRESS '+json.dumps({'phase':'loading_model'}),flush=True)
    tokenizer=AutoTokenizer.from_pretrained(p['model'],revision=p['revision'],trust_remote_code=False)
    config=AutoConfig.from_pretrained(p['model'],revision=p['revision'],trust_remote_code=False)
    model=AutoModelForCausalLM.from_pretrained(p['model'],revision=p['revision'],config=config,torch_dtype=model_dtype(config,device),attn_implementation='sdpa',trust_remote_code=False,use_safetensors=True).to(device).eval()
    adapter=p.get('adapter_path')
    if adapter: model=PeftModel.from_pretrained(model,adapter).eval()
    def generate(text, history=None):
        messages=([{'role':'system','content':p['system_prompt']}] if p.get('system_prompt') else [])+(history if history is not None else [{'role':'user','content':text}])
        ids=tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,return_tensors='pt').to(device)
        limit=min(getattr(model.config,'max_position_embeddings',4096),4096)
        if ids.shape[-1]+256>limit: raise ValueError(f'Input uses {ids.shape[-1]} tokens; exceeds available context {limit-256}. No truncation performed')
        kwargs={'attention_mask':torch.ones_like(ids),'max_new_tokens':256,'do_sample':False,'pad_token_id':tokenizer.eos_token_id}
        if kind=='playground' and history is not None:
            import threading, time
            streamer=TextIteratorStreamer(tokenizer,skip_prompt=True,skip_special_tokens=True)
            output={}
            def produce():
                try:
                    with torch.inference_mode(): output['tokens']=model.generate(ids,streamer=streamer,**kwargs)
                except BaseException as exc:
                    output['error']=exc
                    streamer.on_finalized_text('',stream_end=True)
            thread=threading.Thread(target=produce,daemon=True);thread.start();sequence=0;buffer='';last_flush=time.monotonic()
            def flush_text(text):
                nonlocal sequence
                for offset in range(0,len(text),160):
                    sequence+=1
                    print('LLM_TRON_CHAT '+json.dumps({'seq':sequence,'text':text[offset:offset+160]},ensure_ascii=True),flush=True)
            for part in streamer:
                buffer+=part
                if len(buffer)>=120 or time.monotonic()-last_flush>=.25:
                    flush_text(buffer);buffer='';last_flush=time.monotonic()
            if buffer: flush_text(buffer)
            thread.join()
            if 'error' in output: raise output['error']
            out=output['tokens']
        else:
            with torch.inference_mode(): out=model.generate(ids,**kwargs)
        tail=out[0,ids.shape[-1]:]
        return {'output':tokenizer.decode(tail,skip_special_tokens=True),'generation_limit_reached':len(tail)>=256 and int(tail[-1])!=tokenizer.eos_token_id,'input_tokens':ids.shape[-1]}
    if kind in ('model_check','playground'): print('LLM_TRON_PROGRESS '+json.dumps({'phase':'generating'}),flush=True)
    if kind=='model_check':
        p['system_prompt']=''; result={'probe':generate('Reply with a short greeting.'),'gpu_memory_bytes':peak_memory()}
    elif kind=='playground': result=generate(p['input'],p.get('messages'))
    elif kind=='evaluation':
        result=evaluate_examples(p,model,generate)
    else: raise ValueError('Unknown task')
    Path(result_path).write_text(json.dumps(result,ensure_ascii=False))

if __name__=='__main__': main(sys.argv[1],sys.argv[2])
