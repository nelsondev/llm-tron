"""Optional, observational graph checks on generated validation responses."""
import json
import os
import random
import subprocess
from pathlib import Path

RUNTIME = Path(__file__).resolve().parent / 'validator_runtime' / 'checkpoint.mjs'


def generate_response(torch, model, tokenizer, prompt, system_prompt, device):
    messages=([{'role':'system','content':system_prompt}] if system_prompt else [])+[{'role':'user','content':prompt}]
    ids=tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,return_tensors='pt').to(device)
    limit=getattr(model.config,'max_position_embeddings',None)
    if isinstance(limit,int) and ids.shape[-1]+128>limit:
        raise ValueError('Prompt leaves fewer than 128 generation tokens; no truncation was performed')
    pad_id=tokenizer.pad_token_id if tokenizer.pad_token_id is not None else tokenizer.eos_token_id
    with torch.inference_mode():
        output=model.generate(ids,attention_mask=torch.ones_like(ids),max_new_tokens=128,do_sample=False,pad_token_id=pad_id)
    return tokenizer.decode(output[0,ids.shape[-1]:],skip_special_tokens=True)


def run_checkpoint(torch, model, tokenizer, job, device, step, runtime=RUNTIME, generate=generate_response, invoke=subprocess.run):
    """Report optional graph results without changing model state, RNG or loss selection."""
    config=job.get('checkpoint_validation')
    if not config:return None
    valid=[row['example'] for row in job['dataset'] if row['split']=='valid'][:config['samples']]
    print(json.dumps({'event':'validator_check_started','step':step,'total':len(valid)}),flush=True)
    prior_training=model.training; prior_cache=getattr(model.config,'use_cache',None)
    cpu_rng=torch.get_rng_state();python_rng=random.getstate()
    api=torch.cuda if device=='cuda' else getattr(torch,'xpu',None) if device=='xpu' else None
    gpu_rng=api.get_rng_state() if api is not None else None
    examples=[];generation_errors=[]
    try:
        model.eval();model.config.use_cache=True
        for index,item in enumerate(valid):
            ident=item.get('id',index+1)
            if type(ident) is not int or ident<1:ident=index+1
            try:
                response=generate(torch,model,tokenizer,item['input'],job.get('system_prompt',''),device)
                examples.append({'example_id':ident,'input':item['input'],'reference':item['output'],'output':response})
            except Exception as exc:
                generation_errors.append({'example_id':ident,'status':'error','message':f'Generation failed ({type(exc).__name__})'})
                if isinstance(exc,torch.OutOfMemoryError) and api is not None:api.empty_cache()
        if examples:
            payload=json.dumps({'definition':config['definition'],'examples':examples},ensure_ascii=False)
            process=invoke(['node',str(runtime)],input=payload,text=True,capture_output=True,timeout=120,check=False,env=os.environ.copy())
            if process.returncode:
                raise RuntimeError('Graph runtime failed; check worker logs and external service configuration')
            result=json.loads(process.stdout)
            if not isinstance(result,dict) or not isinstance(result.get('counts'),dict):raise ValueError('Invalid graph runtime response')
        else:result={'counts':{'pass':0,'fail':0,'metric':0,'error':0,'skipped':0},'mean':None,'examples':[]}
        result['counts']['error']+=len(generation_errors)
        shown=(result.get('examples',[])+generation_errors)[:3]
        event={'event':'validator_checkpoint','step':step,'samples':len(valid),'counts':result['counts'],'mean':result.get('mean'),'nodes':result.get('nodes',[]),'examples':shown,'omitted_examples':max(0,len(valid)-len(shown))}
        while len(json.dumps(event,ensure_ascii=False))>3800 and event['examples']:
            event['examples'].pop();event['omitted_examples']+=1
        while len(json.dumps(event,ensure_ascii=False))>3800 and event['nodes']:
            event['nodes'].pop();event['omitted_nodes']=event.get('omitted_nodes',0)+1
        return event
    except Exception as exc:
        detail='Graph scoring timed out after 120 seconds' if isinstance(exc,subprocess.TimeoutExpired) else 'Worker graph runtime is unavailable' if isinstance(exc,FileNotFoundError) else f'Checkpoint graph check unavailable ({type(exc).__name__})'
        return {'event':'validator_checkpoint','step':step,'samples':len(valid),'error':detail}
    finally:
        model.config.use_cache=prior_cache
        if prior_training:model.train()
        else:model.eval()
        torch.set_rng_state(cpu_rng);random.setstate(python_rng)
        if api is not None and gpu_rng is not None:
            api.set_rng_state(gpu_rng)
            try:api.empty_cache()
            except Exception:pass
