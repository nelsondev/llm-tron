export function formatWorkerEvent(message) {
  try {
    const e=JSON.parse(message)
    if(!e || typeof e!=='object') return String(message)
    if(e.event==='checkpoint') return `checkpoint ${e.step} · validation loss ${e.validation_loss} · best step ${e.best_step}`
    if(e.step != null) {
      const loss=Number.isFinite(e.loss)?` · loss ${e.loss}`:''
      const memory=Number.isFinite(e.gpu_peak_bytes)?` · peak tensors ${(e.gpu_peak_bytes/1048576).toFixed(0)} MiB${Number.isFinite(e.gpu_reserved_peak_bytes)?` · peak reserved ${(e.gpu_reserved_peak_bytes/1048576).toFixed(0)} MiB`:''}${Number.isFinite(e.gpu_device_used_bytes)?` · runtime used ${(e.gpu_device_used_bytes/1048576).toFixed(0)} MiB`:''}`:''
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
