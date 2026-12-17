import assert from 'node:assert/strict'
import { copiedStudyOptions, copiedTrialForm } from '../src/study-draft.js'
const fields=[{key:'steps'},{key:'learning_rate'},{key:'lora_rank'}]
const defaults={steps:true,steps_min:1,steps_max:100,learning_rate:true,learning_rate_min:0.00001,learning_rate_max:0.001,lora_rank:true,lora_rank_min:2,lora_rank_max:8,trial_limit:12,time_hours:4}
const study={search_space:{steps:[100,400],learning_rate:[0.00002,0.0002]},sampler:'gaussian',exploration_rate:0.15,trial_limit:50,time_limit_seconds:7200}
const result=copiedStudyOptions(study,defaults,fields)
assert.deepEqual([result.steps_min,result.steps_max],[100,400])
assert.equal(result.lora_rank,false)
assert.equal(result.sampler,'gaussian')
assert.equal(result.exploration_percent,15)
assert.equal(result.trial_limit,50)
assert.equal(result.time_hours,2)
assert.equal(copiedStudyOptions({...study,time_limit_seconds:null},defaults,fields).time_hours,null)
assert.equal(defaults.lora_rank,true)
const run={base_model:'org/model',version_id:4};const config={steps:240,lora_rank:12,learning_rate:0.00008,max_seq_length:1024,seed:7,lora_dropout:0.2}
const form=copiedTrialForm('Research',run,config,{id:3},{id:4},options=>({lora_dropout:options.lora_dropout,attention_implementation:options.attention_implementation}))
assert.deepEqual([form.model_id,form.version_id,form.steps,form.lora_rank,form.learning_rate,form.lora_dropout,form.seed,form.prompt_id],[3,4,240,12,0.00008,0.2,7,'source'])
assert.equal(form.attention_implementation,'sdpa')
assert.equal(copiedTrialForm('Research',run,config,null,null,()=>({})).model_id,'')
console.log('Study drafts retain search ranges, sampler and time budget')
