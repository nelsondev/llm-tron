// Center new ranges on the winning observation; only the training system's
// absolute valid limits constrain exploration beyond the original study.
const SEARCH_LIMITS={steps:[1,10000],learning_rate:[0.000001,0.001],lora_rank:[1,64],lora_dropout:[0,0.5],weight_decay:[0,1],l1_regularization:[0,0.1],l2_regularization:[0,0.1]}
export function rangeForFixedValue(key, value) {
  const limits=SEARCH_LIMITS[key]
  if (!limits || !Number.isFinite(value) || value<limits[0] || value>limits[1]) return null
  const [low,high]=limits
  let min,max
  if (key==='lora_dropout' || key==='weight_decay') {
    const half=key==='lora_dropout' ? 0.1 : Math.max(0.05,value/2)
    min=value-half;max=value+half
  } else if ((key==='l1_regularization' || key==='l2_regularization') && value===0) {
    min=0;max=0.00001
  } else {
    min=value/2;max=value*(key==='steps' ? 1.5 : 2)
  }
  min=Math.max(low,min);max=Math.min(high,max)
  if (key==='steps' || key==='lora_rank') { min=Math.floor(min);max=Math.ceil(max) }
  else { min=Math.max(low,Number(min.toPrecision(12)));max=Math.min(high,Number(max.toPrecision(12))) }
  return min<max ? [min,max] : null
}
export function rangeAroundBest(key, range, value) {
  if (!Array.isArray(range) || range.length!==2 || !range.every(Number.isFinite) || range[0]>=range[1]) return range
  const limits=SEARCH_LIMITS[key]
  if (!limits || !Number.isFinite(value) || value<limits[0] || value>limits[1]) return [...range]
  const [low,high]=limits
  let min,max
  if (key==='learning_rate' && value>0) { min=Math.max(low,value/2);max=Math.min(high,value*2) }
  else { const half=(range[1]-range[0])/4;min=Math.max(low,value-half);max=Math.min(high,value+half) }
  if (key==='steps' || key==='lora_rank') { min=Math.max(low,Math.floor(min));max=Math.min(high,Math.ceil(max)) }
  else { min=Math.max(low,Number(min.toPrecision(12)));max=Math.min(high,Number(max.toPrecision(12))) }
  return min<max ? [min,max] : [...range]
}

export function copiedStudyOptions(study, defaults, fields, trial={}) {
  const form={...defaults}
  const space=study.search_space || {}
  for(const field of fields){
    const range=space[field.key]
    form[field.key]=Array.isArray(range) && range.length===2
    const value=trial.params?.[field.key] ?? trial.config?.[field.key]
    const suggested=form[field.key] ? rangeAroundBest(field.key,range,value) : rangeForFixedValue(field.key,value)
    if(suggested) [form[`${field.key}_min`],form[`${field.key}_max`]]=suggested
  }
  form.sampler=study.sampler || 'tpe'
  form.exploration_percent=(study.exploration_rate ?? 0)*100
  form.trial_limit=study.trial_limit
  form.time_hours=study.time_limit_seconds == null ? null : study.time_limit_seconds/3600
  return form
}

export function copiedTrialForm(studyName, run, config, model, version, trainingOptions) {
  return {
    name:`${studyName.slice(0,70)} · best`,base_model:run.base_model,
    model_id:model?.id || '',version_id:version?.id || '',
    evaluation_samples:config.evaluation_samples ?? 8,prompt_id:'source',
    steps:config.steps ?? 10,lora_rank:config.lora_rank ?? 8,
    learning_rate:config.learning_rate ?? 0.0001,max_seq_length:config.max_seq_length ?? 512,
    seed:config.seed ?? 42,...trainingOptions({...config,attention_implementation:config.attention_implementation ?? 'sdpa'}),
  }
}
