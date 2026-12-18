"""Merge a pinned, unquantized LoRA adapter on CPU into a new export archive."""
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path


def progress(phase):
    print('LLM_TRON_PROGRESS '+json.dumps({'phase':phase}),flush=True)


def available_memory():
    values=[]
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            if line.startswith('MemAvailable:'): values.append(int(line.split()[1])*1024)
    except (OSError,ValueError,IndexError): pass
    try:
        limit=Path('/sys/fs/cgroup/memory.max').read_text().strip();used=int(Path('/sys/fs/cgroup/memory.current').read_text())
        if limit!='max': values.append(max(0,int(limit)-used))
    except (OSError,ValueError): pass
    try:
        limit=int(Path('/sys/fs/cgroup/memory/memory.limit_in_bytes').read_text());used=int(Path('/sys/fs/cgroup/memory/memory.usage_in_bytes').read_text())
        if limit<2**60: values.append(max(0,limit-used))
    except (OSError,ValueError): pass
    return min(values) if values else None


def main(job_path,result_path):
    from huggingface_hub import HfApi
    from transformers import AutoConfig,AutoModelForCausalLM,AutoTokenizer
    from peft import PeftConfig,PeftModel
    import torch,transformers,peft
    job=json.loads(Path(job_path).read_text());p=job['payload'];directory=Path(job_path).parent
    adapter=Path(p['adapter_path']);output=directory/'merged';archive=directory/'merged.zip'
    progress('checking_export')
    info=HfApi().model_info(p['model'],revision=p['revision'],files_metadata=True)
    weights=sum(int(f.size or 0) for f in (info.siblings or []) if f.rfilename.endswith('.safetensors') and not f.rfilename.startswith('original/'))
    if weights<=0: raise ValueError('The pinned model has no discoverable safetensors weights; this export format is unsupported')
    if type(p.get('max_bytes')) is not int or p['max_bytes']<=0: raise ValueError('The web export limit is unavailable')
    if weights>p['max_bytes']: raise ValueError('The base model weights exceed the web service export size limit')
    required=weights*3+1024**3
    if shutil.disk_usage(directory).free<required: raise ValueError('Not enough worker storage for the model, merged files, and archive')
    cache=Path(os.environ.get('HF_HOME',str(Path.home()/'.cache/huggingface')))
    while not cache.exists() and cache!=cache.parent: cache=cache.parent
    if shutil.disk_usage(cache).free<weights+512*1024**2: raise ValueError('Not enough storage for the model cache')
    memory=available_memory()
    if memory is not None and memory<weights*2+1024**3: raise ValueError('Not enough available worker RAM for a CPU merge')
    config=AutoConfig.from_pretrained(p['model'],revision=p['revision'],trust_remote_code=False)
    if getattr(config,'quantization_config',None): raise ValueError('Merging quantized base models is not supported')
    adapter_config=PeftConfig.from_pretrained(str(adapter))
    if str(adapter_config.peft_type).upper().split('.')[-1]!='LORA': raise ValueError('Only LoRA adapters can be merged')
    if adapter_config.base_model_name_or_path and adapter_config.base_model_name_or_path!=p['model']: raise ValueError('Adapter base model does not match the pinned model')
    progress('loading_model')
    model=AutoModelForCausalLM.from_pretrained(p['model'],revision=p['revision'],config=config,torch_dtype='auto',low_cpu_mem_usage=True,device_map={'':'cpu'},trust_remote_code=False,use_safetensors=True)
    tokenizer=AutoTokenizer.from_pretrained(p['model'],revision=p['revision'],trust_remote_code=False)
    progress('merging_adapter')
    merged=PeftModel.from_pretrained(model,str(adapter),is_trainable=False).merge_and_unload(safe_merge=True)
    progress('saving_export');output.mkdir()
    merged.save_pretrained(output,safe_serialization=True,max_shard_size='2GB');tokenizer.save_pretrained(output)
    manifest={'format':'huggingface-transformers-safetensors','base_model':p['model'],'base_revision':p['revision'],'adapter_run_id':p['adapter_run_id'],'adapter_attempt_id':p['adapter_attempt_id'],'torch':torch.__version__,'transformers':transformers.__version__,'peft':peft.__version__}
    (output/'llm-tron-manifest.json').write_text(json.dumps(manifest,indent=2))
    progress('packaging_export')
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_STORED,allowZip64=True) as bundle:
        for path in sorted(output.rglob('*')):
            if path.is_symlink(): raise ValueError('Unexpected symlink in merged output')
            if path.is_file(): bundle.write(path,path.relative_to(output).as_posix())
    Path(result_path).write_text(json.dumps({'archive':str(archive),'manifest':manifest}))

if __name__=='__main__': main(sys.argv[1],sys.argv[2])
