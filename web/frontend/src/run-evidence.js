// Interpret only facts supplied by the run detail endpoint.
export function runEvidence(detail){
 const summary=detail.overview || {},run=detail.run || {},attempt=summary.attempt_id
 const events=(detail.events || []).filter(e=>attempt==null ? !e.attempt_id : e.attempt_id===attempt)
 const parsed=events.flatMap(record=>{try{const value=JSON.parse(record.message);return value && typeof value==='object'?[{...value,record}]:[]}catch{return []}})
 const points=parsed.filter(e=>Number.isFinite(e.step) && (Number.isFinite(e.loss) || Number.isFinite(e.validation_loss)))
 const checkpoints=parsed.filter(e=>e.event==='checkpoint' && Number.isFinite(e.validation_loss))
 const best=checkpoints.reduce((a,b)=>!a || b.validation_loss<a.validation_loss ? b : a,null)
 const graphChecks=(detail.validator_events || []).filter(e=>attempt==null ? !e.attempt_id : e.attempt_id===attempt).flatMap(record=>{try{const value=JSON.parse(record.message);return value?.event==='validator_checkpoint'?[{...value,event_record:record}]:[]}catch{return []}}).reverse()
 const pruned=Number.isInteger(summary.pruned_at_step) && ['cancelled','cancelling'].includes(run.status)
 const state=pruned ? (run.status==='cancelling'?'Pruning':'Pruned') : run.pause_requested ? (run.pause_acknowledged?'Paused':'Pausing') : run.status
 return {events,parsed,points,graphChecks,state,pruned,bestStep:Number.isFinite(summary.best_step)?summary.best_step:best?.step,bestLoss:Number.isFinite(summary.best_validation_loss)?summary.best_validation_loss:best?.validation_loss,adapterAvailable:!!summary.adapter_available,comparisonAvailable:(detail.artifacts || []).some(a=>a.name==='evaluation.json' && a.attempt_id===attempt),partial:!!summary.events_truncated || pruned || ['failed','interrupted','cancelled','running','preparing','cancelling'].includes(run.status)}
}
