import {workerTerminalStats} from './worker-output.js'

const phases={loading_tokenizer:'Loading tokenizer',loading_model:'Loading model',training:'Training',validating:'Validating',saving_checkpoint:'Saving checkpoint',saving_adapter:'Saving adapter',generating:'Generating response',checking_export:'Checking export',merging_adapter:'Merging adapter',saving_export:'Saving merged model',packaging_export:'Packaging model',hashing_export:'Checking archive',uploading_export:'Uploading model',verifying_export:'Verifying upload'}
const taskNames={model_check:'Model check',evaluation:'Evaluation',playground:'Chat response',model_export:'Merged model export'}
function parsed(value){try{return typeof value==='string'?JSON.parse(value):value || {}}catch{return {}}}
function measurement(label,completed,total){
 if(!Number.isFinite(completed) || !Number.isFinite(total) || total<=0 || completed<0)return null
 return {label,completed,total,percent:Math.max(0,Math.min(100,Math.round(100*completed/total)))}
}
export function workerActivity(worker={},stale=false){
 const queue=worker.queue || {total:0,items:[]},activity=worker.activity || null,online=worker.state==='online',delayed=online && Number.isFinite(worker.age_seconds) && worker.age_seconds>=30
 const state=activity?.status || activity?.state,paused=activity?.type==='training' && !!activity.pause_requested,stopping=state==='cancelling'
 const name=activity?.type==='training' ? activity.name : taskNames[activity?.kind] || 'Worker task'
 let phase=null,progress=null
 if(activity?.type==='training'){
  phase=state==='preparing' ? 'Preparing training' : 'Starting training'
  for(const message of activity.events || []){
   const e=parsed(message)
   if(e.event==='phase' && phases[e.phase]){phase=phases[e.phase];progress=null}
   else if(e.event==='validation_progress'){phase='Validating';progress=measurement('Validation examples',e.completed,e.total)}
   else if(e.event==='validator_check_started'){phase='Running project validator';progress=null}
   else if(e.event==='validator_checkpoint'){phase='Finishing checkpoint';progress=null}
   else if(e.event==='checkpoint'){phase=Number.isFinite(activity.steps) && e.step>=activity.steps ? 'Finishing training' : 'Training';progress=null}
   else if(e.event==='token_preflight'){phase='Checking examples';progress=null}
   else if(e.event==='attention_implementation'){phase='Loading model';progress=null}
   else if(Number.isFinite(e.step) && Number.isFinite(e.loss)){phase='Training';progress=null}
  }
 }else if(activity){
  const p=parsed(activity.progress);phase=activity.kind==='model_check'?'Checking model':activity.kind==='evaluation'?'Preparing evaluation':activity.kind==='playground'?'Preparing response':'Preparing task'
  if(phases[p.phase])phase=phases[p.phase]
  else if(p.phase==='generating' || p.event==='chat_stream')phase=activity.kind==='model_check'?'Checking model':'Generating response'
  else if(activity.kind==='evaluation' && Number.isFinite(p.total))phase=p.phase==='base'?'Evaluating starting model':p.phase==='adapter'?'Evaluating model':'Evaluating'
  progress=measurement(activity.kind==='model_export'?'Bytes uploaded':'Generations',p.completed,p.total)
 }
 if(paused){phase=activity.pause_acknowledged?'Paused':'Pausing';progress=null}
 if(stopping){phase='Stopping';progress=null}
 let headline,detail=''
 if(stale){headline='Status unavailable';detail='Reconnecting to the app. The worker may still be running.'}
 else if(!online){headline='Worker offline';detail=activity?'The last reported job may still be running. Waiting for the worker to reconnect.':queue.total?'Queued work will wait for a worker.':'Connect a worker to run jobs.'}
 else if(delayed){headline='Connection delayed';detail=activity?'Showing the last reported activity while waiting for the worker.':'Waiting for the next worker heartbeat.'}
 else if(activity){headline=phase;detail=[activity.project_name,name].filter(Boolean).join(' · ')}
 else if(worker.queue_paused){headline='Queue paused';detail=queue.total ? `${queue.total} queued ${queue.total===1?'job':'jobs'} waiting.` : 'New jobs will wait until the queue resumes.'}
 else if(queue.total){headline='Waiting to start';detail=`${queue.total} queued ${queue.total===1?'job':'jobs'}.`}
 else{headline='Ready for work';detail=worker.name || 'Worker connected'}
 const caps=Array.isArray(worker.details?.capabilities)?worker.details.capabilities:[]
 const items=(queue.items || []).map(item=>({...item,reason:stale?'Status unavailable':!online?'Worker offline':worker.queue_paused?'Queue paused':item.paused?'Run paused':(item.required_capabilities || []).some(cap=>!caps.includes(cap))?'Needs a compatible worker':'Waiting'}))
 return {headline,detail,phase,progress:online && !stale && !delayed ? progress : null,activity,name,online,delayed,stale,paused,stopping,queue:{...queue,items},stats:online && !stale && !delayed ? workerTerminalStats(worker) : {group:null,steps:null,vmem:null},recentProblem:worker.recent_problem || null}
}
export function activityProgress(worker,stale=false){
 const model=workerActivity(worker,stale);if(!model.online || model.stale || model.delayed || !model.activity)return null
 if(model.progress)return {label:`${model.phase} · ${model.progress.completed} / ${model.progress.total}`,percent:model.progress.percent}
 const steps=model.stats.steps
 return model.phase==='Training' && steps ? {label:`Training ${steps.current} / ${steps.total} steps`,percent:steps.percent}:null
}
export function workerTaskName(item){return item?.type==='training' ? item.name : taskNames[item?.kind || item?.name] || 'Worker task'}
