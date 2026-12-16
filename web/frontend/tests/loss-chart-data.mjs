import assert from 'node:assert/strict'
import { varyingParameters, normalizeParameter, formatParameter, lossAxisBounds } from '../src/loss-chart-data.js'
const rows=[{config:{steps:100,learning_rate:0.00001,lora_rank:8}}, {config:{steps:200,learning_rate:0.0001,lora_rank:8}}, {config:{steps:300},params:{learning_rate:0.001}}]
const parameters=varyingParameters(rows)
assert.deepEqual(parameters.map(p=>p.key),['steps','learning_rate'])
assert.deepEqual(normalizeParameter(parameters[0]),[0,50,100])
assert.deepEqual(parameters[1].values,[0.00001,0.0001,0.001])
assert.equal(formatParameter(0.00001),'0.00001')
assert.deepEqual(varyingParameters([{config:{steps:5}},{config:{steps:5}}]),[])
assert.deepEqual(normalizeParameter({min:1,max:3,values:[1,null,3]}),[0,null,100])
console.log('Loss charts normalize changing parameters without mixing units')

assert.deepEqual(lossAxisBounds([2,3,9],'auto','linear'),{min:undefined,max:undefined,error:''})
const focused=lossAxisBounds([2.68,2.69,4],'best','linear')
assert.ok(focused.min<2.68 && focused.max>2.69 && focused.max<4)
assert.equal(lossAxisBounds([1,2],'manual','logarithmic','0','2').error.length>0,true)
assert.equal(lossAxisBounds([1,2],'manual','linear','4','2').error.length>0,true)
assert.deepEqual(lossAxisBounds([1,2],'manual','linear','1.1','1.5'),{min:1.1,max:1.5,error:''})
