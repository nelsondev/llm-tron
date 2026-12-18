import assert from 'node:assert/strict'
import { analyzeValidators } from '../src/validator-engine.js'
const definition={steps:[{id:'json',kind:'parse_json'},{id:'title',kind:'required',path:'title'},{id:'ingredients',kind:'nonempty',path:'ingredients'},{id:'regex',kind:'regex',pattern:'recipe',flags:'i'},{id:'custom',kind:'expression',expression:'output.ingredients.length >= 2',requires_json:true},{id:'number',kind:'expression',expression:'output.ingredients.length',requires_json:true}]}
const evaluation={base_aggregate:{},examples:[{example_id:1,input:'Make food',reference:'',output:'{"title":"recipe","ingredients":["a","b"]}',base:{output:'not json recipe'}}]}
const [row]=await analyzeValidators(definition,evaluation)
assert.deepEqual(row.adapter.map(x=>x.status),['pass','pass','pass','pass','pass','metric'])
assert.equal(row.adapter[5].value,2)
assert.deepEqual(row.base.map(x=>x.status),['fail','skipped','skipped','pass','skipped','skipped'])
const checks={steps:[{id:'loop',kind:'expression',expression:'(()=>{while(true){} })()'},{id:'network',kind:'expression',expression:'typeof fetch === "undefined" && typeof process === "undefined" && typeof require === "undefined"'},{id:'missing',kind:'expression',expression:'output.nope.x',requires_json:false},{id:'bad-regex',kind:'regex',pattern:'[',flags:''},{id:'message',kind:'expression',expression:'({pass:false,message:"Needs work"})'}]}
const [safe]=await analyzeValidators(checks,{examples:[{example_id:2,input:'x',output:'text'}]})
assert.equal(safe.adapter[0].status,'error')
assert.equal(safe.adapter[1].status,'pass')
assert.equal(safe.adapter[2].status,'error')
assert.equal(safe.adapter[3].status,'error')
assert.equal(safe.adapter[4].message,'Needs work')
assert.equal(safe.base,null)
console.log('Validators isolate JavaScript, preserve errors and skip dependent JSON checks')
const graph={graph:1,steps:[{id:'json',kind:'parse_json'},{id:'good',kind:'required',path:'title'},{id:'bad',kind:'regex',pattern:'oops',flags:''},{id:'follow',kind:'expression',expression:'output.title === "Recipe"',requires_json:true}],edges:[{from:'source',to:'json',when:'always'},{from:'json',to:'good',when:'pass'},{from:'json',to:'bad',when:'fail'},{from:'good',to:'follow',when:'pass'}]}
const graphOutput=await analyzeValidators(graph,{examples:[{example_id:3,input:'x',output:'{"title":"Recipe"}'},{example_id:4,input:'x',output:'oops'}]})
assert.deepEqual(graphOutput[0].adapter.map(x=>x.status),['pass','pass','skipped','pass'])
assert.deepEqual(graphOutput[1].adapter.map(x=>x.status),['fail','skipped','pass','skipped'])
const legacy={steps:[{id:'json',kind:'parse_json'},{id:'field',kind:'required',path:'title'},{id:'regex',kind:'regex',pattern:'oops',flags:''}]}
const {toGraph,graphProblem}=await import('../src/validator-graph.js')
const converted=toGraph(legacy)
assert.equal(graphProblem(converted),'')
const checkEval={examples:[{example_id:5,input:'x',output:'oops'}]}
const convertedChecks=(await analyzeValidators(converted,checkEval))[0].adapter
assert.deepEqual(convertedChecks.slice(0,-1),(await analyzeValidators(legacy,checkEval))[0].adapter)
assert.equal(convertedChecks.at(-1).status,'pass')
assert.equal(toGraph({graph:1,steps:[],edges:[]}).steps[0].kind,'result')
assert.match(graphProblem({...converted,edges:[{from:converted.steps[1].id,to:converted.steps[0].id,when:'always'},{from:converted.steps[0].id,to:converted.steps[1].id,when:'always'}]}),/cycle/)
console.log('Graph branches follow outcomes and legacy chains preserve results')
const logic={graph:1,steps:[{id:'a',kind:'regex',pattern:'apple',flags:''},{id:'b',kind:'regex',pattern:'banana',flags:''},{id:'all',kind:'all'},{id:'any',kind:'any'},{id:'not',kind:'not'}],edges:[{from:'source',to:'a',when:'always'},{from:'source',to:'b',when:'always'},{from:'a',to:'all',when:'always'},{from:'b',to:'all',when:'always'},{from:'a',to:'any',when:'always'},{from:'b',to:'any',when:'always'},{from:'b',to:'not',when:'always'}]}
const logicRows=await analyzeValidators(logic,{examples:[{example_id:10,input:'x',output:'apple'},{example_id:11,input:'x',output:'apple banana'},{example_id:12,input:'x',output:'pear'}]})
assert.deepEqual(logicRows.map(r=>r.adapter.map(c=>c.status)),[['pass','fail','fail','pass','pass'],['pass','pass','pass','pass','fail'],['fail','fail','fail','fail','pass']])
console.log('Logic nodes combine and invert real check results')
const finalGraph={graph:1,steps:[{id:'check',kind:'regex',pattern:'yes',flags:''},{id:'final',kind:'result'}],edges:[{from:'source',to:'check',when:'always'},{from:'check',to:'final',when:'always'}]}
const finals=await analyzeValidators(finalGraph,{examples:[{example_id:13,input:'',output:'yes'},{example_id:14,input:'',output:'no'}]})
assert.deepEqual(finals.map(row=>row.adapter[1].status),['pass','fail'])
console.log('Result node reflects its upstream outcome')
const {rewireEdges}=await import('../src/validator-graph.js')
const rewired=rewireEdges(logic.steps,logic.edges,'a','not','pass',{from:'b',to:'not'})
assert.ok(rewired.some(edge=>edge.from==='a' && edge.to==='not' && edge.when==='pass'))
assert.ok(!rewired.some(edge=>edge.from==='b' && edge.to==='not'))
assert.throws(()=>rewireEdges(logic.steps,logic.edges,'all','a','always',{from:'source',to:'a'}),/cycle/)
assert.ok(logic.edges.some(edge=>edge.from==='source' && edge.to==='a'))
const multirewire=rewireEdges(logic.steps,logic.edges,'a','all','fail',{from:'b',to:'all'})
assert.equal(multirewire.filter(edge=>edge.to==='all').length,1)
console.log('Rewiring validates first and preserves unrelated connections')
const valueGraph={graph:1,steps:[{id:'text',kind:'string',constant:'grade strictly'},{id:'expr',kind:'expression',expression:'value === "grade strictly"',requires_json:false},{id:'number',kind:'number',constant:'2.5'},{id:'flag',kind:'boolean',constant:false}],edges:[{from:'source',to:'text',when:'always'},{from:'text',to:'expr',when:'always'},{from:'source',to:'number',when:'always'},{from:'source',to:'flag',when:'always'}]}
const values=(await analyzeValidators(valueGraph,{examples:[{example_id:20,input:'x',output:'hello'}]}))[0].adapter
assert.deepEqual(values.map(v=>v.status),['pass','pass','metric','fail'])
assert.equal(values[2].value,2.5)
const realFetch=globalThis.fetch, requests=[]
try{
  globalThis.fetch=async (url,options)=>{requests.push({url,options});return new Response(JSON.stringify({response:'PASS'}),{status:200,headers:{'Content-Type':'application/json'}})}
  const apiGraph={graph:1,steps:[{id:'constant',kind:'string',constant:'strict'},{id:'judge',kind:'api',api_url:'http://localhost:11434/api/generate',api_method:'POST',api_body:'{"prompt":"{{value}}: {{text}}","stream":false}',api_expression:'response.response === "PASS"'},{id:'after',kind:'expression',expression:'value.response === "PASS"',requires_json:false}],edges:[{from:'source',to:'constant',when:'always'},{from:'constant',to:'judge',when:'always'},{from:'judge',to:'after',when:'always'}]}
  const judged=(await analyzeValidators(apiGraph,{examples:[{example_id:21,input:'x',output:'quoted "response"\nnext'}]}))[0].adapter
  assert.deepEqual(judged.map(v=>v.status),['pass','pass','pass'])
  assert.equal(JSON.parse(requests[0].options.body).prompt,'strict: quoted "response"\nnext')
  assert.equal(requests[0].options.credentials,'omit')
  globalThis.fetch=async ()=>new Response('{}',{status:401})
  assert.equal((await analyzeValidators(apiGraph,{examples:[{example_id:21,input:'x',output:'test'}]}))[0].adapter[1].status,'error')
}finally{globalThis.fetch=realFetch}
console.log('Constant values and external JSON validators preserve values and report request failures')
const {autoLayout}=await import('../src/validator-graph.js')
const placed=autoLayout([{id:'a',x:0,y:0},{id:'b',x:0,y:100},{id:'end',x:0,y:0}],[{from:'source',to:'a'},{from:'source',to:'b'},{from:'a',to:'end'},{from:'b',to:'end'}])
assert.equal(placed.positions.a.x,340)
assert.equal(placed.positions.b.x,340)
assert.equal(placed.positions.end.x,660)
assert.notEqual(placed.positions.a.y,placed.positions.b.y)
console.log('Auto-arrangement follows dependencies and separates branches')
const combined={graph:1,steps:[{id:'a',kind:'boolean',constant:true},{id:'b',kind:'boolean',constant:false},{id:'final',kind:'result'}],edges:[{from:'source',to:'a',when:'always'},{from:'source',to:'b',when:'always'},{from:'a',to:'final',when:'always'},{from:'b',to:'final',when:'always'}]}
assert.equal(graphProblem(combined),'')
assert.equal((await analyzeValidators(combined,{examples:[{example_id:30,input:'',output:'test'}]}))[0].adapter[2].status,'fail')
assert.equal((await analyzeValidators({...combined,steps:combined.steps.map(s=>s.id==='final'?{...s,result_operation:'any'}:s)},{examples:[{example_id:30,input:'',output:'test'}]}))[0].adapter[2].status,'pass')
assert.equal(rewireEdges(combined.steps,combined.edges,'b','final','pass').filter(e=>e.to==='final').length,2)
const skippedCombined={...combined,edges:combined.edges.map(e=>e.from==='b' && e.to==='final'?{...e,when:'pass'}:e)}
assert.equal((await analyzeValidators(skippedCombined,{examples:[{example_id:30,input:'',output:'test'}]}))[0].adapter[2].status,'skipped')
const measurementResult={graph:1,steps:[{id:'n',kind:'number',constant:'2.5'},{id:'final',kind:'result'}],edges:[{from:'source',to:'n',when:'always'},{from:'n',to:'final',when:'always'}]}
assert.equal((await analyzeValidators(measurementResult,{examples:[{example_id:31,input:'',output:'x'}]}))[0].adapter[1].value,2.5)
console.log('Result nodes combine checks and preserve single-input measurements')
const {snapToGrid}=await import('../src/validator-graph.js')
assert.equal(snapToGrid(28),20)
assert.equal(snapToGrid(33),40)
assert.equal(snapToGrid(-33),-40)
assert.equal(snapToGrid(-28),-20)
console.log('Graph positions snap consistently on either side of the origin')
const {inferencePresets,requestHeaders}=await import('../src/inference-presets.js')
assert.deepEqual(requestHeaders('openai',new URL('https://api.openai.com/v1/chat/completions'),'secret'),{Authorization:'Bearer secret'})
assert.equal(requestHeaders('gemini',new URL('https://generativelanguage.googleapis.com/v1beta/models/test:generateContent'),'secret')['x-goog-api-key'],'secret')
assert.equal(requestHeaders('claude',new URL('https://api.anthropic.com/v1/messages'),'secret')['anthropic-dangerous-direct-browser-access'],'true')
assert.throws(()=>requestHeaders('openai',new URL('https://evil.example/'),'secret'),/official HTTPS/)
assert.throws(()=>requestHeaders('openai',new URL('http://api.openai.com/'),'secret'),/official HTTPS/)
assert.throws(()=>requestHeaders('openai',new URL('https://api.openai.com/'),'bad\nkey'),/API key/)
assert.deepEqual(requestHeaders('ollama',new URL('http://localhost:11434/'),undefined),{})
const originalFetch=globalThis.fetch
try{
  for(const [provider,preset] of Object.entries(inferencePresets)){
    let request
    globalThis.fetch=async (url,options)=>{request={url,options};const payload=provider==='ollama'?{response:'PASS'}:provider==='gemini'?{candidates:[{content:{parts:[{text:'PASS'}]}}]}:provider==='claude'?{content:[{type:'text',text:'PASS'}]}:{choices:[{message:{content:'PASS'}}]};return new Response(JSON.stringify(payload),{status:200})}
    const api={id:'judge',kind:'api',api_provider:provider,api_url:preset.url,api_method:'POST',api_body:preset.body,api_expression:preset.expression}
    const check=(await analyzeValidators({graph:1,steps:[api],edges:[{from:'source',to:'judge',when:'always'}]},{examples:[{example_id:50,input:'input',output:'output',reference:'reference'}]},()=>{}, {[provider]:'key'}))[0].adapter[0]
    assert.equal(check.status,'pass',provider)
    assert.equal(JSON.parse(request.options.body).stream ?? false,false)
    assert.equal(request.options.credentials,'omit')
  }
}finally{globalThis.fetch=originalFetch}
console.log('Inference presets format requests and confine provider credentials to official HTTPS hosts')
const {readPresetFields,updatePresetField}=await import('../src/inference-presets.js')
for(const [provider,preset] of Object.entries(inferencePresets)){
  let node={api_provider:provider,api_url:preset.url,api_body:preset.body}
  const initial=readPresetFields(node)
  assert.equal(initial.model,'',provider)
  assert.equal(initial.modelEditable,true,provider)
  assert.match(initial.prompt,/\{\{text\}\}/,provider)
  node={...node,...updatePresetField(node,'model','example-model')}
  assert.equal(readPresetFields(node).model,'example-model',provider)
  node={...node,...updatePresetField(node,'prompt','Custom rubric: {{input}} / {{text}}')}
  assert.equal(readPresetFields(node).prompt,'Custom rubric: {{input}} / {{text}}',provider)
  if(provider==='gemini')assert.match(node.api_url,/models\/example-model:generateContent/)
  else assert.equal(JSON.parse(node.api_body).model,'example-model')
}
const customPreset={api_provider:'openai',api_url:inferencePresets.openai.url,api_body:JSON.stringify({model:'x',messages:[{role:'system',content:'keep'},{role:'user',content:'old'}],temperature:0.3})}
const changedPreset=updatePresetField(customPreset,'prompt','new')
assert.deepEqual(JSON.parse(changedPreset.api_body),{model:'x',messages:[{role:'system',content:'keep'},{role:'user',content:'new'}],temperature:0.3})
assert.equal(readPresetFields({...customPreset,api_body:'{"messages":{}}'}).promptEditable,false)
assert.equal(updatePresetField({...customPreset,api_body:'broken'},'model','x'),null)
console.log('Guided inference settings preserve custom request fields')

// Semantic services return measurements, with thresholds only when explicitly configured.
const semanticOriginalFetch=globalThis.fetch, semanticRequests=[]
try{
  globalThis.fetch=async (url,options)=>{semanticRequests.push(JSON.parse(options.body));return new Response(JSON.stringify({embeddings:[[1,0],[0.6,0.8]]}),{status:200})}
  const scoreNode={id:'score',kind:'embedding',score_url:'http://localhost:11434/api/embed',score_model:'embeddinggemma',score_compare:'reference',score_threshold:''}
  const scoreGraph={graph:1,steps:[scoreNode],edges:[{from:'source',to:'score',when:'always'}]}
  const sample={examples:[{example_id:1,input:'question',reference:'answer',output:'response'}]}
  let [scored]=await analyzeValidators(scoreGraph,sample)
  assert.equal(scored.adapter[0].status,'metric');assert.ok(Math.abs(scored.adapter[0].value-0.6)<1e-10)
  assert.deepEqual(semanticRequests[0],{model:'embeddinggemma',input:['answer','response'],truncate:false})
  scoreNode.score_threshold='0.7';[scored]=await analyzeValidators(scoreGraph,sample);assert.equal(scored.adapter[0].status,'fail')
  const before=semanticRequests.length;[scored]=await analyzeValidators(scoreGraph,{examples:[{example_id:1,input:'q',output:'response'}]});assert.equal(scored.adapter[0].status,'skipped');assert.equal(semanticRequests.length,before)
  globalThis.fetch=async()=>new Response(JSON.stringify({embeddings:[[0,0],[1,0]]}),{status:200});[scored]=await analyzeValidators(scoreGraph,sample);assert.equal(scored.adapter[0].status,'error')
  scoreNode.kind='cross_encoder';scoreNode.score_url='http://localhost:8080/rerank';scoreNode.score_compare='input';scoreNode.score_threshold='0.5'
  globalThis.fetch=async(url,options)=>{semanticRequests.push(JSON.parse(options.body));return new Response(JSON.stringify([{index:0,score:0.72}]),{status:200})}
  ;[scored]=await analyzeValidators(scoreGraph,sample);assert.equal(scored.adapter[0].status,'pass');assert.deepEqual(semanticRequests.at(-1),{query:'question',texts:['response'],raw_scores:false})
  scoreNode.score_threshold='';[scored]=await analyzeValidators(scoreGraph,sample);assert.equal(scored.adapter[0].value,0.72)
}finally{globalThis.fetch=semanticOriginalFetch}

// A debugger may pause execution before a node, including external side effects.
{
  const events=[], externalFetch=globalThis.fetch;let resume, called=false
  const node={id:'api-debug',kind:'api',api_url:'http://localhost/check',api_method:'POST',api_body:'{}',api_expression:'response.ok'}
  const graph={graph:1,steps:[node],edges:[{from:'source',to:node.id,when:'always'}]}
  globalThis.fetch=async()=>{called=true;return new Response('{"ok":true}',{status:200})}
  try{
    const running=analyzeValidators(graph,{examples:[{example_id:1,input:'q',output:'answer'}]},()=>{},{},async event=>{events.push(event);if(event.phase==='before')await new Promise(resolve=>{resume=resolve})})
    await new Promise(resolve=>setTimeout(resolve,0));assert.equal(called,false);assert.equal(events[0].id,node.id);assert.deepEqual(events[0].edges,[{from:'source',to:node.id,when:'always'}])
    resume();const [row]=await running;assert.equal(called,true);assert.equal(row.adapter[0].status,'pass');assert.equal(events[1].check.status,'pass')
  }finally{globalThis.fetch=externalFetch}
}

// Numeric measurements can be compared and branched without treating errors as numbers.
{
  const number={id:'n',kind:'number',constant:'0.8'},compare={id:'c',kind:'number_compare',number_operator:'gte',number_target:'0.8'},range={id:'r',kind:'number_range',number_min:'0.7',number_max:'0.8'}
  const graph={graph:1,steps:[number,compare,range],edges:[{from:'source',to:'n',when:'always'},{from:'n',to:'c',when:'always'},{from:'c',to:'r',when:'pass'}]}
  const evaluation={examples:[{example_id:1,input:'q',output:'a'}]}
  let [row]=await analyzeValidators(graph,evaluation);assert.deepEqual(row.adapter.map(check=>check.status),['metric','pass','pass'])
  compare.number_operator='gt';[row]=await analyzeValidators(graph,evaluation);assert.deepEqual(row.adapter.map(check=>check.status),['metric','fail','skipped'])
  compare.number_operator='lte';range.number_max='0.79';[row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[2].status,'fail')
  number.constant='nope';[row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[1].status,'error')
  const expression={id:'e',kind:'expression',expression:'0.25'};const next={id:'next',kind:'number_compare',number_operator:'lt',number_target:'0.3'}
  ;[row]=await analyzeValidators({graph:1,steps:[expression,next],edges:[{from:'source',to:'e',when:'always'},{from:'e',to:'next',when:'always'}]},evaluation);assert.equal(row.adapter[1].status,'pass')
  const scoring={id:'score',kind:'embedding',score_threshold:''};const target={id:'target',kind:'number_compare'}
  assert.throws(()=>rewireEdges([scoring,target],[],'score','target','pass'),/minimum score/)
  const invalid={graph:1,steps:[scoring,target],edges:[{from:'source',to:'score',when:'always'},{from:'score',to:'target',when:'fail'}]};assert.match(graphProblem(invalid),/old Pass or Fail/)
  scoring.score_threshold='0.7';assert.equal(rewireEdges([scoring,target],[],'score','target','pass')[0].when,'pass')
}

// Alternative embedding measures use the correct score and threshold direction.
{
  const originalFetch=globalThis.fetch
  globalThis.fetch=async()=>new Response(JSON.stringify({embeddings:[[1,0],[0.6,0.8]]}),{status:200})
  try{
    const node={id:'s',kind:'embedding',score_url:'http://localhost:11434/api/embed',score_model:'embeddinggemma',score_compare:'reference',score_threshold:'',score_metric:'cosine_distance'}
    const graph={graph:1,steps:[node],edges:[{from:'source',to:'s',when:'always'}]},evaluation={examples:[{example_id:1,input:'q',reference:'r',output:'a'}]}
    let [row]=await analyzeValidators(graph,evaluation);assert.ok(Math.abs(row.adapter[0].value-0.4)<1e-10)
    node.score_threshold='0.5';[row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[0].status,'pass')
    node.score_threshold='0.3';[row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[0].status,'fail')
    node.score_metric='euclidean';node.score_threshold='';[row]=await analyzeValidators(graph,evaluation);assert.ok(Math.abs(row.adapter[0].value-Math.sqrt(0.8))<1e-10)
    node.score_metric='dot';[row]=await analyzeValidators(graph,evaluation);assert.ok(Math.abs(row.adapter[0].value-0.6)<1e-10)
  }finally{globalThis.fetch=originalFetch}
}
// Numeric transforms compose with comparisons and reject invalid arithmetic.
{
  const number={id:'n',kind:'number',constant:'0.8'},math={id:'m',kind:'number_math',math_operation:'multiply',math_operand:'100'},check={id:'c',kind:'number_compare',number_operator:'gte',number_target:'80'}
  const graph={graph:1,steps:[number,math,check],edges:[{from:'source',to:'n',when:'always'},{from:'n',to:'m',when:'always'},{from:'m',to:'c',when:'always'}]},evaluation={examples:[{example_id:1,input:'q',output:'a'}]}
  let [row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[1].value,80);assert.equal(row.adapter[2].status,'pass')
  math.math_operation='divide';math.math_operand='0';[row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[1].status,'error');assert.equal(row.adapter[2].status,'error')
  number.constant='-1';math.math_operation='sqrt';[row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[1].status,'error')
  assert.throws(()=>rewireEdges([number,math,check],[],'m','c','pass'),/numeric value/)
}
{
  const nodes=[{id:'n',kind:'number',constant:'5'},{id:'clamp',kind:'number_clamp',number_min:'0',number_max:'1'}]
  const graph={graph:1,steps:nodes,edges:[{from:'source',to:'n',when:'always'},{from:'n',to:'clamp',when:'always'}]}
  const [row]=await analyzeValidators(graph,{examples:[{example_id:1,input:'q',output:'a'}]});assert.equal(row.adapter[1].value,1)
}

// Trigonometric functions use radians; invalid domains remain visible as errors.
{
  const number={id:'n',kind:'number',constant:String(Math.PI/2)},math={id:'m',kind:'number_math',math_operation:'sin',math_operand:''}
  const graph={graph:1,steps:[number,math],edges:[{from:'source',to:'n',when:'always'},{from:'n',to:'m',when:'always'}]},evaluation={examples:[{example_id:1,input:'q',output:'a'}]}
  let [row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[1].value,1)
  number.constant='1';math.math_operation='acos';[row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[1].value,0)
  number.constant='2';math.math_operation='asin';[row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[1].status,'error')
  number.constant='100';math.math_operation='log10';[row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[1].value,2)
  const {mathOperationGroups}=await import('../src/validator-math.js');assert.ok(mathOperationGroups.some(group=>group.label==='Trigonometry' && group.items.length===6))
  const {validatorCategories,validatorNodes}=await import('../src/validator-nodes.js');const items=validatorCategories.flatMap(group=>group.sections.flatMap(section=>section.items));assert.equal(new Set(items).size,items.length);assert.ok(items.every(id=>validatorNodes[id]))
}

// Typed ports carry real values, support multiple inputs, and retain branch errors.
{
  const nodes=[{id:'out',kind:'example_value',name:'Response',value_field:'output'}, {id:'json',kind:'json_get',name:'Ingredients',value_path:'ingredients'}, {id:'all',kind:'collection_op',name:'Nonempty',value_operation:'all',value_predicate:'nonempty'}, {id:'count',kind:'collection_op',name:'Count',value_operation:'count',value_predicate:'nonempty'}, {id:'two',kind:'number',name:'Two',constant:'2'}, {id:'compare',kind:'value_compare',name:'Compare',value_operation:'gte'}]
  const edges=[{from:'source',to:'out',when:'always',port:'start'},{from:'out',to:'json',when:'always',port:'value'},{from:'json',to:'all',when:'always',port:'list'},{from:'json',to:'count',when:'always',port:'list'},{from:'source',to:'two',when:'always'},{from:'count',to:'compare',when:'always',port:'a'},{from:'two',to:'compare',when:'always',port:'b'}]
  const graph={graph:1,steps:nodes,edges},evaluation={examples:[{example_id:1,input:'recipe',output:'{"ingredients":["flour","sugar"]}'}]}
  assert.equal(graphProblem(graph),'')
  let [row]=await analyzeValidators(graph,evaluation);assert.deepEqual(row.adapter.map(check=>check.status),['pass','pass','pass','metric','metric','pass']);assert.equal(row.adapter[3].value,2)
  evaluation.examples[0].output='{"ingredients":["", "sugar"]}';[row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[2].status,'fail')
  evaluation.examples[0].output='{"other":[]}';[row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[1].status,'skipped');assert.equal(row.adapter[2].status,'skipped')
  assert.throws(()=>rewireEdges([...nodes,{id:'math',kind:'binary_math',value_operation:'add'}],edges,'out','math','always',null,'a'),/needs|type/)
  const duplicate=rewireEdges(nodes,edges,'two','compare','always',null,'a');assert.equal(duplicate.filter(edge=>edge.from==='two'&&edge.to==='compare').length,2)
}
{
  const {computeValueNode}=await import('../src/validator-values.js')
  assert.equal(computeValueNode({kind:'text_op',value_operation:'length'}, {value:'a😀'}, {},'').value,2)
  assert.deepEqual(computeValueNode({kind:'text_op',value_operation:'split',value_arg:','},{value:'a,b'}, {},'').value,['a','b'])
  assert.equal(computeValueNode({kind:'text_op',value_operation:'replace',value_arg:'x',value_arg2:'z'},{value:'xx'}, {},'').value,'zz')
  assert.equal(computeValueNode({kind:'binary_math',value_operation:'divide'},{a:8,b:2},{},'').value,4)
  assert.throws(()=>computeValueNode({kind:'binary_math',value_operation:'divide'},{a:8,b:0},{},''),/finite/)
  assert.equal(computeValueNode({kind:'choose'},{condition:false,yes:'a',no:'b'},{},'').value,'b')
  assert.equal(computeValueNode({kind:'surface_similarity',value_operation:'edit_distance'},{a:'kitten',b:'sitting'},{},'').value,3)
  assert.equal(computeValueNode({kind:'surface_similarity',value_operation:'overlap'},{a:'A cat',b:'a dog'},{},'').value,1/3)
  assert.throws(()=>computeValueNode({kind:'surface_similarity',value_operation:'edit_distance'},{a:'a'.repeat(2000),b:'b'.repeat(2000)},{},''),/too long/)
}
{
  const nodes=[{id:'yes',kind:'string',constant:'approved'}, {id:'no',kind:'string',constant:'denied'}, {id:'condition',kind:'boolean',constant:false}, {id:'choose',kind:'choose'}]
  const graph={graph:1,steps:nodes,edges:[{from:'source',to:'yes',when:'always'},{from:'source',to:'no',when:'always'},{from:'source',to:'condition',when:'always'},{from:'condition',to:'choose',when:'always',port:'condition'},{from:'yes',to:'choose',when:'always',port:'yes'},{from:'no',to:'choose',when:'always',port:'no'}]}
  const [row]=await analyzeValidators(graph,{examples:[{example_id:1,input:'q',output:'a'}]});assert.equal(row.adapter[3].status,'pass')
  const extra={id:'compare',kind:'text_op',value_operation:'length',value_arg:'',value_arg2:''};graph.steps.push(extra);graph.edges.push({from:'choose',to:'compare',when:'always',port:'value'});const [second]=await analyzeValidators(graph,{examples:[{example_id:1,input:'q',output:'a'}]});assert.equal(second.adapter[4].value,6)
}

// Unified math accepts either a fixed operand or a second connected value.
{
  const nodes=[{id:'a',kind:'number',name:'A',constant:'8'},{id:'b',kind:'number',name:'B',constant:'2'},{id:'m',kind:'number_math',name:'Math',math_operation:'subtract',math_operand:'99',math_input:'connected'}]
  const graph={graph:1,steps:nodes,edges:[{from:'source',to:'a',when:'always'},{from:'source',to:'b',when:'always'},{from:'b',to:'m',when:'always',port:'operand'},{from:'a',to:'m',when:'always'}]}
  const evaluation={examples:[{example_id:1,input:'q',output:'a'}]}
  assert.equal(graphProblem(graph),'');let [row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[2].value,6)
  nodes[1].constant='nope';[row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[2].status,'error')
  const legacy={graph:1,steps:[nodes[0],{id:'b',kind:'number',constant:'2'},{id:'m',kind:'binary_math',name:'Math',value_operation:'subtract'}],edges:[{from:'source',to:'a',when:'always'},{from:'source',to:'b',when:'always'},{from:'a',to:'m',when:'always',port:'a'},{from:'b',to:'m',when:'always',port:'b'}]}
  const migrated=toGraph(legacy);assert.equal(migrated.steps[2].kind,'number_math');assert.equal(migrated.steps[2].math_input,'connected');assert.equal(migrated.edges.find(e=>e.from==='b' && e.to==='m').port,'operand');[row]=await analyzeValidators(migrated,evaluation);assert.equal(row.adapter[2].value,6)
  assert.equal(rewireEdges(nodes,graph.edges,'a','m','always',null,'operand').find(e=>e.port==='operand').from,'a')
}

// List constants feed the same typed list operations as split and JSON arrays.
{
  const list={id:'list',name:'List',kind:'list',constant:'["flour","sugar"]'},count={id:'count',name:'Count',kind:'collection_op',value_operation:'count',value_predicate:'nonempty'}
  const graph={graph:1,steps:[list,count],edges:[{from:'source',to:'list',when:'always'},{from:'list',to:'count',when:'always',port:'list'}]}
  assert.equal(graphProblem(graph),'');const evaluation={examples:[{example_id:1,input:'q',output:'a'}]}
  let [row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[1].value,2)
  list.constant='{}';[row]=await analyzeValidators(graph,evaluation);assert.equal(row.adapter[0].status,'error');assert.equal(row.adapter[1].status,'error')
  const arranged=autoLayout([{id:'a',y:0},{id:'b',y:1}],[{from:'source',to:'a'},{from:'source',to:'b'}],{a:350,b:120});assert.ok(arranged.positions.b.y-arranged.positions.a.y>=350)
}

// Graph files are versioned and reject unsupported formats and oversized input.
{
  const {encodeGraphFile,decodeGraphFile}=await import('../src/validator-file.js')
  const draft={graph:1,steps:[],edges:[]};assert.deepEqual(decodeGraphFile(encodeGraphFile(draft)),draft)
  assert.throws(()=>decodeGraphFile('{'),/valid JSON/)
  assert.throws(()=>decodeGraphFile(JSON.stringify({format:'llm-tron-validator',version:2,definition:draft})),/supported/)
  assert.throws(()=>decodeGraphFile('x'.repeat(300000)),/256 KB/)
}
const {credentialRequirements,nodeCredentialEnvName}=await import('../src/inference-presets.js')
const authenticatedNodes=[{id:'custom-1',name:'Custom judge',kind:'api',api_url:'http://localhost:8000',auth_mode:'bearer'},{id:'score',name:'Reranker',kind:'cross_encoder',score_url:'https://example.test/rerank',auth_mode:'api_key'},{id:'cloud',name:'OpenAI',kind:'api',api_provider:'openai',api_url:'https://api.openai.com/v1/chat/completions'}]
assert.deepEqual(credentialRequirements(authenticatedNodes).map(x=>x.id),['node:custom-1','node:score','openai'])
assert.equal(nodeCredentialEnvName('a-b'),'LLM_TRON_VALIDATOR_NODE_612D62_KEY')
assert.deepEqual(requestHeaders('max',new URL('http://localhost:8000'),'token','bearer'),{Authorization:'Bearer token'})
assert.deepEqual(requestHeaders(null,new URL('https://example.test'),'token','api_key'),{'x-api-key':'token'})
assert.throws(()=>requestHeaders(null,new URL('https://example.test'),'bad\nvalue','bearer'))
let captured=[]
const savedFetch=globalThis.fetch
try{
 globalThis.fetch=async (url,options)=>{captured.push({url,options});return new Response(JSON.stringify(url.includes('rerank')?[{index:0,score:0.8}]:{answer:'PASS'}),{status:200,headers:{'Content-Type':'application/json'}})}
 const withAuth={graph:1,steps:[{...authenticatedNodes[0],api_method:'POST',api_body:'{}',api_expression:'response.answer === "PASS"'},{...authenticatedNodes[1],score_compare:'input',score_threshold:''}],edges:[{from:'source',to:'custom-1',when:'always'},{from:'source',to:'score',when:'always'}]}
 const checks=(await analyzeValidators(withAuth,{examples:[{example_id:1,input:'input',output:'output'}]},()=>{},{'node:custom-1':'secret-a','node:score':'secret-b'}))[0].adapter
 assert.deepEqual(checks.map(x=>x.status),['pass','metric'])
 assert.equal(captured[0].options.headers.Authorization,'Bearer secret-a');assert.equal(captured[1].options.headers['x-api-key'],'secret-b');assert.equal(captured[0].options.redirect,'error')
 captured=[];const missing=(await analyzeValidators(withAuth,{examples:[{example_id:1,input:'input',output:'output'}]}))[0].adapter
 assert.deepEqual(missing.map(x=>x.status),['error','error']);assert.equal(captured.length,0)
}finally{globalThis.fetch=savedFetch}
console.log('External nodes use per-node credentials without saving or redirecting them')
const {credentialScope,bindCredentialScope}=await import('../src/inference-presets.js')
assert.deepEqual(credentialScope({id:'openai',endpoint:'https://api.openai.com/v1/chat/completions'},4),{slot:'provider:openai',endpoint:'https://api.openai.com'})
const endpointA=credentialScope({id:'node:custom-1',endpoint:'http://localhost:8000/api'},4),endpointB=credentialScope({id:'node:custom-1',endpoint:'http://localhost:8001/api'},4)
assert.notDeepEqual(endpointA,endpointB)
const memory={'node:custom-1':'secret'};bindCredentialScope(memory,'node:custom-1',endpointA);bindCredentialScope(memory,'node:custom-1',endpointB);assert.equal(memory['node:custom-1'],undefined)
