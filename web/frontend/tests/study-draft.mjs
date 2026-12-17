import assert from 'node:assert/strict'
import { copiedStudyOptions, copiedTrialForm, rangeAroundBest, rangeForFixedValue } from '../src/study-draft.js'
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
assert.deepEqual(rangeAroundBest('learning_rate',[0.00001,0.001],0.0001),[0.00005,0.0002])
assert.deepEqual(rangeAroundBest('learning_rate',[0.00001,0.001],0.00001),[0.000005,0.00002])
assert.deepEqual(rangeAroundBest('steps',[100,500],300),[200,400])
assert.deepEqual(rangeAroundBest('steps',[100,500],100),[1,200])
assert.deepEqual(rangeAroundBest('learning_rate',[0.00001,0.0001],0.0001),[0.00005,0.0002])
assert.deepEqual(rangeAroundBest('lora_rank',[1,5],1),[1,2])
assert.deepEqual(rangeAroundBest('lora_dropout',[0,0.4],0),[0,0.1])
assert.deepEqual(rangeAroundBest('weight_decay',[0,0.2],0.2),[0.15,0.25])
assert.deepEqual(rangeAroundBest('l1_regularization',[0,0.001],0.0005),[0.00025,0.00075])
assert.deepEqual(rangeAroundBest('l2_regularization',[0,0.001],0.0005),[0.00025,0.00075])
assert.deepEqual(rangeAroundBest('learning_rate',[0.00001,0.001],undefined),[0.00001,0.001])
const narrowed=copiedStudyOptions(study,defaults,fields,{params:{steps:300,learning_rate:0.0001}})
assert.deepEqual([narrowed.steps_min,narrowed.steps_max],[225,375])
assert.deepEqual([narrowed.learning_rate_min,narrowed.learning_rate_max],[0.00005,0.0002])
assert.equal(narrowed.lora_rank,false)
const withFixed=copiedStudyOptions(study,defaults,fields,{params:{steps:300,learning_rate:0.0001},config:{lora_rank:12}})
assert.equal(withFixed.lora_rank,false)
assert.deepEqual([withFixed.lora_rank_min,withFixed.lora_rank_max],[6,24])
assert.deepEqual(rangeForFixedValue('steps',200),[100,300])
assert.deepEqual(rangeForFixedValue('learning_rate',0.0001),[0.00005,0.0002])
assert.deepEqual(rangeForFixedValue('lora_rank',8),[4,16])
assert.deepEqual(rangeForFixedValue('lora_dropout',0.05),[0,0.15])
assert.deepEqual(rangeForFixedValue('weight_decay',0.01),[0,0.06])
assert.deepEqual(rangeForFixedValue('l1_regularization',0),[0,0.00001])
assert.deepEqual(rangeForFixedValue('l2_regularization',0.0001),[0.00005,0.0002])
assert.deepEqual(rangeForFixedValue('lora_rank',64),[32,64])
assert.equal(rangeForFixedValue('steps',undefined),null)
const allKeys=['steps','learning_rate','lora_rank','lora_dropout','weight_decay','l1_regularization','l2_regularization']
const allSpace={steps:[100,500],learning_rate:[0.00001,0.001],lora_rank:[4,20],lora_dropout:[0,0.4],weight_decay:[0,0.2],l1_regularization:[0,0.001],l2_regularization:[0,0.001]}
const best={steps:300,learning_rate:0.0001,lora_rank:12,lora_dropout:0.2,weight_decay:0.1,l1_regularization:0.0005,l2_regularization:0.0005}
const all=copiedStudyOptions({...study,search_space:allSpace},defaults,allKeys.map(key=>({key})),{params:best})
for(const key of allKeys){assert.equal(all[key],true);assert.ok(all[`${key}_min`] <= best[key] && all[`${key}_max`] >= best[key]);assert.ok(all[`${key}_min`] < all[`${key}_max`])}
const run={base_model:'org/model',version_id:4};const config={steps:240,lora_rank:12,learning_rate:0.00008,max_seq_length:1024,seed:7,lora_dropout:0.2}
const form=copiedTrialForm('Research',run,config,{id:3},{id:4},options=>({lora_dropout:options.lora_dropout,attention_implementation:options.attention_implementation}))
assert.deepEqual([form.model_id,form.version_id,form.steps,form.lora_rank,form.learning_rate,form.lora_dropout,form.seed,form.prompt_id],[3,4,240,12,0.00008,0.2,7,'source'])
assert.equal(form.attention_implementation,'sdpa')
assert.equal(copiedTrialForm('Research',run,config,null,null,()=>({})).model_id,'')
console.log('Study drafts retain search ranges, sampler and time budget')
