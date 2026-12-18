"""GPU model verification, playground and validation inference worker."""
import json, sys, time
from pathlib import Path

_resident_model = None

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


def main(job_path, result_path, resident=False):
    import torch
    from device import device_name, peak_memory, model_dtype
    from transformers import AutoTokenizer, AutoModelForCausalLM, AutoConfig, TextIteratorStreamer
    from peft import PeftModel
    job=json.loads(Path(job_path).read_text()); p=job['payload']; kind=job['kind']
    device=device_name()
    global _resident_model
    key=(p['model'],p['revision'],p.get('adapter_attempt_id'))
    load_started=time.monotonic();reused=bool(resident and _resident_model and _resident_model[0]==key)
    if resident and _resident_model and _resident_model[0]==key:
        tokenizer,model=_resident_model[1:]
    else:
        # The runner replaces this process when identity changes, so two GPU
        # models never coexist while switching adapters.
        if resident and _resident_model: raise ValueError('Resident model identity changed')
        print('LLM_TRON_PROGRESS '+json.dumps({'phase':'loading_model'}),flush=True)
        tokenizer=AutoTokenizer.from_pretrained(p['model'],revision=p['revision'],trust_remote_code=False)
        config=AutoConfig.from_pretrained(p['model'],revision=p['revision'],trust_remote_code=False)
        model=AutoModelForCausalLM.from_pretrained(p['model'],revision=p['revision'],config=config,torch_dtype=model_dtype(config,device),attn_implementation='sdpa',trust_remote_code=False,use_safetensors=True).to(device).eval()
        adapter=p.get('adapter_path')
        if adapter: model=PeftModel.from_pretrained(model,adapter).eval()
        if resident: _resident_model=(key,tokenizer,model)
    load_seconds=time.monotonic()-load_started
    def generate(text, history=None):
        tokenization_started=time.monotonic()
        messages=([{'role':'system','content':p['system_prompt']}] if p.get('system_prompt') else [])+(history if history is not None else [{'role':'user','content':text}])
        ids=tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,return_tensors='pt').to(device)
        tokenization_seconds=time.monotonic()-tokenization_started
        limit=min(getattr(model.config,'max_position_embeddings',4096),4096)
        if ids.shape[-1]+256>limit: raise ValueError(f'Input uses {ids.shape[-1]} tokens; exceeds available context {limit-256}. No truncation performed')
        kwargs={'attention_mask':torch.ones_like(ids),'max_new_tokens':256,'do_sample':False,'pad_token_id':tokenizer.eos_token_id}
        # Transformers may auto-compile static-cache generation. The compiled
        # CUDA graph is thread-local, while resident chat uses a new generation
        # thread per turn; reuse can assert on the next message and delay the
        # first token while compiling. Keep attention SDPA and the model cached.
        if kind=='playground': kwargs['disable_compile']=True
        generation_started=time.monotonic();first_text_seconds=None
        if kind=='playground' and history is not None:
            import threading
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
                if part and first_text_seconds is None: first_text_seconds=time.monotonic()-generation_started
                buffer+=part
                if buffer and (sequence==0 or len(buffer)>=80 or time.monotonic()-last_flush>=.05):
                    flush_text(buffer);buffer='';last_flush=time.monotonic()
            if buffer: flush_text(buffer)
            thread.join()
            if 'error' in output: raise output['error']
            out=output['tokens']
        else:
            with torch.inference_mode(): out=model.generate(ids,**kwargs)
        tail=out[0,ids.shape[-1]:]
        result={'output':tokenizer.decode(tail,skip_special_tokens=True),'generation_limit_reached':len(tail)>=256 and int(tail[-1])!=tokenizer.eos_token_id,'input_tokens':ids.shape[-1]}
        if kind=='playground':
            result['timings']={'model_reused':reused,'model_load_seconds':round(load_seconds,3),'tokenization_seconds':round(tokenization_seconds,3),'first_text_seconds':round(first_text_seconds,3) if first_text_seconds is not None else None,'generation_seconds':round(time.monotonic()-generation_started,3)}
        return result
    if kind in ('model_check','playground'): print('LLM_TRON_PROGRESS '+json.dumps({'phase':'generating'}),flush=True)
    if kind=='chat_load': result={'ready':True}
    elif kind=='model_check':
        p['system_prompt']=''; result={'probe':generate('Reply with a short greeting.'),'gpu_memory_bytes':peak_memory()}
    elif kind=='playground': result=generate(p['input'],p.get('messages'))
    elif kind=='evaluation':
        result=evaluate_examples(p,model,generate)
    else: raise ValueError('Unknown task')
    Path(result_path).write_text(json.dumps(result,ensure_ascii=False))

def serve_resident():
    import contextlib, os, threading, time, traceback
    parent=os.getppid()
    def watch_parent():
        while os.getppid()==parent: time.sleep(1)
        os._exit(1)
    threading.Thread(target=watch_parent,daemon=True).start()
    for line in sys.stdin:
        request=json.loads(line);done=Path(request['done'])
        try:
            with open(request['log'],'a',encoding='utf-8',buffering=1) as log,contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
                try: main(request['input'],request['output'],resident=True);code=0
                except Exception: traceback.print_exc();code=1
        except Exception: code=1
        temp=done.with_suffix('.tmp');temp.write_text(str(code));temp.replace(done)
        # A failed inference may leave the runtime in an unknown state.
        if code: return

if __name__=='__main__':
    if len(sys.argv)==2 and sys.argv[1]=='--resident': serve_resident()
    else: main(sys.argv[1],sys.argv[2])
