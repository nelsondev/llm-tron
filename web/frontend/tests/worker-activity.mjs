import assert from 'node:assert/strict'
import {workerActivity,activityProgress} from '../src/worker-activity.js'
const worker={state:'online',age_seconds:1,details:{capabilities:[]},queue:{total:1,items:[{type:'training',required_capabilities:['advanced_training_v1']}]},activity:{type:'training',name:'Run',steps:100,events:['{"event":"validation_progress","completed":2,"total":4}','{"step":45,"loss":0.5}']}}
assert.equal(workerActivity(worker).headline,'Training')
assert.equal(activityProgress(worker).percent,45)
assert.equal(workerActivity(worker).queue.items[0].reason,'Needs a compatible worker')
assert.equal(workerActivity({...worker,queue_paused:true}).queue.items[0].reason,'Queue paused')
assert.equal(workerActivity({...worker,age_seconds:31}).headline,'Connection delayed')
assert.equal(workerActivity(worker,true).headline,'Status unavailable')
assert.equal(activityProgress(worker,true),null)
assert.equal(workerActivity({...worker,state:'offline'}).headline,'Worker offline')
const validation={...worker,activity:{...worker.activity,events:['{"event":"validation_progress","completed":2,"total":4}']}}
assert.equal(workerActivity(validation).progress.percent,50)
const noTotal={...worker,activity:{type:'task',kind:'evaluation',progress:'{"completed":2}'}}
assert.equal(workerActivity(noTotal).progress,null)
console.log('Worker activity reflects reported phases and connection state')
