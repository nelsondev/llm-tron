export function formatWorkerEvent(message) {
  try {
    const e=JSON.parse(message)
    if(!e || typeof e!=='object') return String(message)
    if(e.event==='phase') return ({loading_tokenizer:'Loading tokenizer',loading_model:'Loading model',training:'Training',validating:'Validating',saving_checkpoint:'Saving checkpoint',saving_adapter:'Saving adapter'}[e.phase] || 'Working')
    if(e.event==='validator_check_started') return 'Running project validator'
    if(e.event==='validator_checkpoint') return 'Project validator check finished'
    if(e.event==='gpu_memory_limit') return `CUDA allocator limit · ${Math.round(e.fraction*100)}% of GPU memory`
    if(e.event==='batch_size_reduced') return `microbatch reduced to ${e.batch_size} · retry step ${e.step}`
    if(e.event==='early_stopping') return `early stop · step ${e.step} · best ${e.best_step}`
    if(e.event==='checkpoint') return `checkpoint ${e.step} · validation loss ${e.validation_loss} · best step ${e.best_step}`
    if(e.step != null) {
      const loss=Number.isFinite(e.loss)?` · loss ${e.loss}`:''
      const memory=Number.isFinite(e.gpu_peak_bytes)?`${Number.isFinite(e.gpu_allocated_bytes)?` · tensors ${(e.gpu_allocated_bytes/1048576).toFixed(0)} MiB`:''}${Number.isFinite(e.gpu_reserved_bytes)?` · reserved ${(e.gpu_reserved_bytes/1048576).toFixed(0)} MiB`:''}${Number.isFinite(e.gpu_inactive_split_bytes)?` · fragmented ${(e.gpu_inactive_split_bytes/1048576).toFixed(0)} MiB`:''}${e.gpu_cache_released?' · cache released':''} · peak tensors ${(e.gpu_peak_bytes/1048576).toFixed(0)} MiB${Number.isFinite(e.gpu_reserved_peak_bytes)?` · peak reserved ${(e.gpu_reserved_peak_bytes/1048576).toFixed(0)} MiB`:''}${Number.isFinite(e.gpu_device_used_bytes)?` · runtime used ${(e.gpu_device_used_bytes/1048576).toFixed(0)} MiB`:''}`:''
      return `step ${e.step}${loss}${memory}`
    }
    if(e.event==='attention_implementation') return `attention: ${e.implementation}`
    if(e.event==='sequence_selected') return `sequence limit: ${e.limit} tokens · longest ${e.max_tokens} · ceiling ${e.ceiling}`
    if(e.event==='token_preflight') return `token check: ${e.count} examples · max ${e.max} / ${e.limit} · over limit ${e.over_limit}`
    if(e.event==='validation_progress' || e.event==='evaluation_progress') return `${e.event==='validation_progress'?'validation':'evaluation'}: ${e.completed} / ${e.total}`
    if(e.validation_loss != null) return `validation loss: ${e.validation_loss}`
    return JSON.stringify(e)
  } catch { return String(message) }
}
export function workerOutput(worker) {
  if(worker?.state!=='online' || !worker.activity) return []
  const activity=worker.activity
  if(activity.type==='training') return Array.isArray(activity.events) ? activity.events.slice(-100).map(formatWorkerEvent) : []
  try {const progress=JSON.parse(activity.progress || '{}');if(progress?.event==='chat_stream')return ['Generating response'];if(progress?.phase==='loading_model')return ['Loading model'];if(progress?.phase==='generating')return ['Generating response'];if(Number.isFinite(progress?.completed) && Number.isFinite(progress?.total))return [`Progress: ${progress.completed} / ${progress.total}`];return []} catch {return []}
}

export function workerTerminalStats(worker) {
  if (worker?.state !== 'online') return {group:null, steps:null, vmem:null}
  const activity=worker.activity
  let steps=null, group=null
  const g=activity?.group
  if (g?.kind==='optuna' && Number.isInteger(g.completed) && g.completed>=0 && Number.isInteger(g.total) && g.total>0)
    group={...g,percent:Math.max(0,Math.min(100,Math.round(g.completed/g.total*100)))}
  if (activity?.type==='training' && Number.isFinite(activity.steps) && activity.steps>0) {
    let current=Number.isInteger(activity.current_step) && activity.current_step>=0 ? activity.current_step : null
    for (const message of activity.events || []) {
      try { const event=JSON.parse(message); if (Number.isFinite(event.step) && event.step>=0) current=event.step } catch { /* Ignore non-JSON logs. */ }
    }
    if (current!==null) steps={current,total:activity.steps,percent:Math.max(0,Math.min(100,Math.round(current/activity.steps*100)))}
  }
  const gpu=worker.details?.gpus?.[0]
  const total=gpu?.memory_system_total_mib ?? gpu?.memory_total_mib
  const used=gpu?.memory_system_used_mib ?? gpu?.memory_used_mib
  const vmem=!gpu?.memory_estimate && Number.isFinite(total) && total>0 && Number.isFinite(used) && used>=0
    ? {used,total,percent:Math.max(0,Math.min(100,Math.round(used/total*100)))} : null
  return {group,steps,vmem}
}
