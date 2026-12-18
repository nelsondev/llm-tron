import assert from 'node:assert/strict'
import {resultFor,resultCounts} from '../src/validator-results.js'
const graph={steps:[{kind:'regex'},{kind:'result'},{kind:'expression'}]}
const rows=[{adapter:[{status:'fail'},{status:'pass'},{status:'fail'}],base:[{status:'pass'},{status:'fail'}]},{adapter:[{status:'pass'},{status:'error'}]},{adapter:[{status:'fail'},{status:'metric',value:0.7}]},{adapter:[]}]
assert.equal(resultFor(graph,rows[0].adapter).status,'pass')
assert.equal(resultFor(graph,rows[0].base).status,'fail')
assert.equal(resultFor(graph,rows[2].adapter).value,0.7)
assert.deepEqual(resultCounts(graph,rows,'adapter'),{pass:1,fail:0,error:1,skipped:0,metric:1,unavailable:1})
assert.equal(resultFor({steps:[]},rows[0].adapter).status,'unavailable')
console.log('Validator results follow the final result, including non-binary outcomes')
const {advisoryResults}=await import('../src/validator-results.js')
const branching={steps:[{id:'a',kind:'regex'},{id:'r',kind:'result'},{id:'b',kind:'expression'},{id:'c',kind:'number_range'},{id:'d',kind:'expression'}],edges:[{from:'source',to:'a'},{from:'a',to:'r'},{from:'source',to:'b'},{from:'b',to:'c'},{from:'source',to:'d'}]}
const bubbles=advisoryResults(branching,[{status:'fail'},{status:'pass'},{status:'metric',value:2},{status:'pass'},{status:'fail'}])
assert.deepEqual(bubbles.map(x=>x.step.id),['c','d'])
assert.deepEqual(bubbles.map(x=>x.check.status),['pass','fail'])
