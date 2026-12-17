// Copy the search definition separately from the winning trial's fixed settings.
export function copiedStudyOptions(study, defaults, fields) {
  const form={...defaults}
  const space=study.search_space || {}
  for(const field of fields){
    const range=space[field.key]
    form[field.key]=Array.isArray(range) && range.length===2
    if(form[field.key]) [form[`${field.key}_min`],form[`${field.key}_max`]]=range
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
