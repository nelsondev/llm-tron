import assert from 'node:assert/strict'
import {projectReadiness} from '../src/project-readiness.js'
const online={state:'online'},offline={state:'offline'},model=[{status:'verified'}],pending=[{status:'pending'}]
assert.equal(projectReadiness(null,[],offline).id,'loading')
assert.equal(projectReadiness({total:0},[],offline).id,'examples')
assert.equal(projectReadiness({total:3,versions:0},[],offline).id,'versions')
assert.equal(projectReadiness({total:3,versions:1},[],offline,false).id,'loading-models')
assert.equal(projectReadiness({total:3,versions:1},pending,offline).id,'worker')
assert.equal(projectReadiness({total:3,versions:1},pending,online).id,'checking-model')
assert.equal(projectReadiness({total:3,versions:1},model,offline).id,'worker')
assert.equal(projectReadiness({total:3,versions:1},model,{state:'online',details:{training_supported:false}}).title,'Worker needs a GPU')
assert.equal(projectReadiness({total:3,versions:1},model,online,true,true).id,'worker-unknown')
assert.equal(projectReadiness({total:3,versions:1,completed_runs:0},model,online).id,'runs')
assert.equal(projectReadiness({total:3,versions:1,completed_runs:1,completed_evaluations:0},model,online).id,'evaluation')
assert.equal(projectReadiness({total:3,versions:1,completed_runs:1,completed_evaluations:1},model,online).id,'chat')
console.log('Project readiness follows loaded evidence and worker state')
