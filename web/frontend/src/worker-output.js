export function formatWorkerEvent(message) {
  try {
    const e=JSON.parse(message)
    if(!e || typeof e!=='object') return String(message)
    if(e.event==='checkpoint') return `checkpoint ${e.step} · validation loss ${e.validation_loss} · best step ${e.best_step}`
    if(e.step != null) {
      const loss=Number.isFinite(e.loss)?` · loss ${e.loss}`:''
      const memory=Number.isFinite(e.gpu_peak_bytes)?`${Number.isFinite(e.gpu_allocated_bytes)?` · tensors ${(e.gpu_allocated_bytes/1048576).toFixed(0)} MiB`:''}${Number.isFinite(e.gpu_reserved_bytes)?` · reserved ${(e.gpu_reserved_bytes/1048576).toFixed(0)} MiB`:''}${Number.isFinite(e.gpu_inactive_split_bytes)?` · fragmented ${(e.gpu_inactive_split_bytes/1048576).toFixed(0)} MiB`:''}${e.gpu_cache_released?' · cache released':''} · peak tensors ${(e.gpu_peak_bytes/1048576).toFixed(0)} MiB${Number.isFinite(e.gpu_reserved_peak_bytes)?` · peak reserved ${(e.gpu_reserved_peak_bytes/1048576).toFixed(0)} MiB`:''}${Number.isFinite(e.gpu_device_used_bytes)?` · runtime used ${(e.gpu_device_used_bytes/1048576).toFixed(0)} MiB`:''}`:''
      return `step ${e.step}${loss}${memory}`
    }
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
  try {const progress=JSON.parse(activity.progress || '{}');return progress && typeof progress==='object' && Object.keys(progress).length ? [JSON.stringify(progress)] : []} catch {return []}
}

// The sidebar is narrow; retain the useful signal without repeating GPU statistics.
export function compactWorkerEvent(message) {
  try {
    const e=JSON.parse(message)
    if (!e || typeof e !== 'object' || Array.isArray(e)) return null
    if (e.event==='checkpoint' && Number.isFinite(e.validation_loss)) return `step ${e.step} · val ${Number(e.validation_loss).toPrecision(4)}`
    if (Number.isFinite(e.step) && Number.isFinite(e.loss)) return `step ${e.step} · loss ${Number(e.loss).toPrecision(4)}`
    if (e.event==='token_preflight') return e.over_limit ? `token check · ${e.over_limit} over limit` : 'token check · passed'
    if (e.event==='validation_progress' || e.event==='evaluation_progress') return `${e.event==='validation_progress'?'validating':'evaluating'} · ${e.completed}/${e.total}`
    if (Number.isFinite(e.validation_loss)) return `validation loss · ${Number(e.validation_loss).toPrecision(4)}`
    if (e.error || e.status==='failed') return `error · ${e.error || 'task failed'}`
    return null
  } catch {
    const text=String(message).trim()
    return /\b(error|failed|exception|traceback|warning|out of memory)\b/i.test(text) ? text : null
  }
}

export function compactWorkerOutput(worker) {
  if (worker?.state!=='online' || !worker.activity) return []
  const activity=worker.activity
  if (activity.type==='training') return Array.isArray(activity.events) ? activity.events.slice(-100).filter(message=>{ try { const e=JSON.parse(message); return !(Number.isFinite(e?.step) && Number.isFinite(e?.loss) && e.event!=='checkpoint') } catch { return true } }).map(compactWorkerEvent).filter(Boolean) : []
  try {
    const progress=JSON.parse(activity.progress || '{}')
    if (Number.isFinite(progress.completed) && Number.isFinite(progress.total)) return [`progress · ${progress.completed}/${progress.total}`]
    if (progress.error) return [`error · ${progress.error}`]
  } catch { /* Unstructured progress is omitted in the narrow sidebar. */ }
  return []
}

export function workerTerminalStats(worker) {
  if (worker?.state !== 'online') return {steps:null, vmem:null}
  const activity=worker.activity
  let steps=null
  if (activity?.type==='training' && Number.isFinite(activity.steps) && activity.steps>0) {
    let current=null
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
  return {steps,vmem}
}

export function terminalBar(percent, width=10) {
  const known=Number.isFinite(percent)
  const amount=known ? Math.round(Math.max(0,Math.min(100,percent))*width/100) : 0
  return `[${'='.repeat(amount)}${' '.repeat(width-amount)}] ${known ? `${Math.round(Math.max(0,Math.min(100,percent)))}%` : '--'}`
}
