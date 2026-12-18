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
const {definitionSignature,loadEvaluationExamples}=await import('../src/validator-results.js')
assert.equal(definitionSignature({steps:[{id:'a',x:1,y:3}],source:{x:0,y:0}}),definitionSignature({steps:[{y:99,id:'a',x:5}],source:{x:30,y:40}}))
assert.notEqual(definitionSignature({steps:[{id:'a',pattern:'a'}]}),definitionSignature({steps:[{id:'a',pattern:'b'}]}))
const requested=[]
const api=async url=>{requested.push(url);const page=Number(new URL('http://test'+url).searchParams.get('page'));return {total:45,result_hash:'same',examples:Array.from({length:Math.min(20,45-(page-1)*20)},(_,i)=>({example_id:(page-1)*20+i+1}))}}
const loaded=await loadEvaluationExamples(api,'/examples')
assert.equal(loaded.examples.length,45);assert.equal(loaded.examples[44].example_id,45);assert.equal(requested.length,3)
await assert.rejects(()=>loadEvaluationExamples(async url=>{const page=await api(url);return {...page,result_hash:url.includes('page=2')?'changed':'same'}},'/examples'),/changed/)
