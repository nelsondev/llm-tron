import assert from 'node:assert/strict'
import { varyingParameters, normalizeParameter, formatParameter } from '../src/loss-chart-data.js'
const rows=[{config:{steps:100,learning_rate:0.00001,lora_rank:8}}, {config:{steps:200,learning_rate:0.0001,lora_rank:8}}, {config:{steps:300},params:{learning_rate:0.001}}]
const parameters=varyingParameters(rows)
assert.deepEqual(parameters.map(p=>p.key),['steps','learning_rate'])
assert.deepEqual(normalizeParameter(parameters[0]),[0,50,100])
assert.deepEqual(parameters[1].values,[0.00001,0.0001,0.001])
assert.equal(formatParameter(0.00001),'0.00001')
assert.deepEqual(varyingParameters([{config:{steps:5}},{config:{steps:5}}]),[])
assert.deepEqual(normalizeParameter({min:1,max:3,values:[1,null,3]}),[0,null,100])
console.log('Loss charts normalize changing parameters without mixing units')
