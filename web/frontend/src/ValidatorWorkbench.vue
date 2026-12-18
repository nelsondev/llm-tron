<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import UiAccordion from './ui/UiAccordion.vue'
import { resultFor, resultCounts, advisoryResults, definitionSignature, loadEvaluationExamples } from './validator-results.js'
import ValidatorInspector from './ValidatorInspector.vue'
import ValidatorFlow from './ValidatorFlow.vue'
import ValidatorTestPanel from './ValidatorTestPanel.vue'
import ValidatorCredentials from './ValidatorCredentials.vue'
import ValidatorLibraryDialog from './ValidatorLibraryDialog.vue'
import StandardDialog from './StandardDialog.vue'
import { decodeGraphFile, downloadGraphFile, GRAPH_FILE_MAX_BYTES } from './validator-file.js'
import { toGraph, graphProblem, rewireEdges, autoLayout, snapToGrid } from './validator-graph.js'
import { valueDefaults, valueNodeKinds, valuePorts, valueOptions } from './validator-values.js'
import { embeddingMetrics, mathOperations } from './validator-math.js'
import { inferencePresets, readPresetFields, credentialRequirements, credentialScope, bindCredentialScope } from './inference-presets.js'
const props=defineProps({projectId:[String,Number],projectName:{type:String,default:''},taskId:[String,Number],resultHash:String,evaluation:{type:Object,default:()=>({})},library:{type:Boolean,default:false},api:Function,confirmRemoval:Function})
const selectedId=ref(''), graphLibraryOpen=ref(false), importInput=ref(null), graphCandidate=ref(null)
const steps=ref([]),edges=ref([]),source=ref({x:40,y:160}),revision=ref(0),draftReady=ref(false),saveState=ref('Loading…'),saveError=ref('')
const apiApproved=ref(false),apiKeys=ref({}),progress=ref(null),results=ref(null),running=ref(false),error=ref(''),filter=ref('all'),expanded=ref([])
let timer,worker,timeout,token=0,serial=0,disposed=false,saveTimer,dirty=0,persisted=0,saveInFlight=false
const testDraft=ref({input:'',output:'',reference:'',speed:'normal',keys:{}}),testState=ref({running:false,waiting:false,message:'',error:'',node:'',edges:[],checks:{}})
let testWorker=null,testTimer=null,testDeadline=null,testToken=0
const kinds=[['parse_json','Parse JSON'],['required','Required field'],['type','Field type'],['nonempty','Nonempty field'],['regex','Regular expression'],['expression','JavaScript expression'],['all','All (AND)'],['any','Any (OR)'],['not','Not'],['result','Validation result'],['string','Text constant'],['number','Number constant'],['list','List constant'],['boolean','Boolean constant'],['api','API request'],['embedding','Embedding similarity'],['cross_encoder','Cross-encoder score'],['number_compare','Compare number'],['number_range','Number in range'],['number_math','Math operation'],['number_clamp','Clamp number']]
kinds.push(...valueNodeKinds.map(kind=>[kind,({example_value:'Example field',text_op:'Text operation',value_compare:'Compare values',binary_math:'Math with two values',choose:'Choose value',json_get:'Get JSON field',collection_op:'List operation',surface_similarity:'Text overlap / edit distance'})[kind]]))
const requiredProviders=computed(()=>credentialRequirements(steps.value))
watch(requiredProviders,items=>{for(const item of items){const scope=credentialScope(item,props.projectId);bindCredentialScope(apiKeys.value,item.id,scope);bindCredentialScope(testDraft.value.keys,item.id,scope)}},{flush:'sync'})
const missingKeys=computed(()=>requiredProviders.value.some(item=>!apiKeys.value[item.id]?.trim()))
const hasApi=computed(()=>steps.value.some(step=>['api','embedding','cross_encoder'].includes(step.kind)))
const examples=ref([]), examplesLoading=ref(false), analysisState=ref(''), analysisHash=ref(''), resultsPage=ref(1)
const analysisPath=computed(()=>`/projects/${props.projectId}/tasks/${props.taskId}/validator-analyses`)
const hasBase=computed(()=>!!props.evaluation.base_aggregate)
const canRun=computed(()=>draftReady.value && !examplesLoading.value && !validation.value && examples.value.length>0 && (!hasApi.value || (apiApproved.value && !missingKeys.value)) && !running.value)
const hasResults=computed(()=>!!results.value)
defineExpose({running,canRun,hasResults,run,stop})
const selectedIndex=computed(()=>steps.value.findIndex(step=>step.id===selectedId.value))
const selectedStep=computed(()=>selectedId.value==='source' ? {...source.value,id:'source',kind:'source',name:'Model output'} : steps.value[selectedIndex.value] || null)
const needsParseWarning=computed(()=>{const step=selectedStep.value;if(!step || !(['required','type','nonempty'].includes(step.kind) || (step.kind==='expression' && step.requires_json)))return false;const todo=[step.id],seen=new Set();while(todo.length){const node=todo.pop();if(seen.has(node))continue;seen.add(node);for(const edge of edges.value.filter(e=>e.to===node)){if(steps.value.find(s=>s.id===edge.from)?.kind==='parse_json')return false;todo.push(edge.from)}}return true})
const cleanDefinition=computed(()=>({graph:1,source:{...source.value},edges:edges.value.map(edge=>({...edge})),steps:steps.value.map(step=>{
  const value={id:step.id,name:step.name.trim(),kind:step.kind,x:Math.round(step.x),y:Math.round(step.y)}
  if(valueNodeKinds.includes(step.kind))for(const key of Object.keys(valueDefaults[step.kind]))value[key]=step[key]
  if(['required','type','nonempty'].includes(step.kind))value.path=step.path.trim()
  if(step.kind==='type')value.value_type=step.value_type
  if(step.kind==='regex')Object.assign(value,{pattern:step.pattern,flags:step.flags})
  if(step.kind==='expression')Object.assign(value,{expression:step.expression,requires_json:step.requires_json})
  if(['string','number','boolean','list'].includes(step.kind))value.constant=step.constant
  if(step.kind==='api'){Object.assign(value,{api_url:step.api_url,api_method:step.api_method,api_body:step.api_body,api_expression:step.api_expression});if(step.api_provider)value.api_provider=step.api_provider}
  if(['api','embedding','cross_encoder'].includes(step.kind) && step.auth_mode)value.auth_mode=step.auth_mode
  if(step.kind==='number_math'){Object.assign(value,{math_operation:step.math_operation,math_operand:step.math_operand});if(step.math_input)value.math_input=step.math_input}
  if(step.kind==='number_compare')Object.assign(value,{number_operator:step.number_operator,number_target:step.number_target})
  if(['number_range','number_clamp'].includes(step.kind))Object.assign(value,{number_min:step.number_min,number_max:step.number_max})
  if(step.kind==='result' && step.result_operation)value.result_operation=step.result_operation
  if(['embedding','cross_encoder'].includes(step.kind)){Object.assign(value,{score_url:step.score_url,score_compare:step.score_compare,score_threshold:step.score_threshold});if(step.kind==='embedding'){value.score_model=step.score_model;if(step.score_metric)value.score_metric=step.score_metric}}
  return value
})}))
const validation=computed(()=>{
  if(!steps.value.length)return props.library ? '' : 'Add nodes to your project validator to analyze these outputs.'
  if(steps.value.length>21)return 'A validator can contain at most 20 checks.'
  for(const s of cleanDefinition.value.steps){
    if(!s.name || s.name.length>100)return 'Give each validator a name (up to 100 characters).'
    if(['required','type','nonempty'].includes(s.kind) && (!s.path || s.path.length>200 || !s.path.split('.').every(x=>/^(?:[A-Za-z_][A-Za-z0-9_-]*|[0-9]+)$/.test(x))))return 'Enter a dotted field path, such as items.0.name.'
    if(s.kind==='regex' && (!s.pattern || s.pattern.length>512 || !/^(?!.*(.).*\1)[imsu]*$/.test(s.flags)))return 'Enter a regex (up to 512 characters) with optional i, m, s, or u flags.'
    if(s.kind==='expression' && (!s.expression.trim() || s.expression.length>2000))return 'Enter a JavaScript expression up to 2,000 characters.'
    if(['embedding','cross_encoder'].includes(s.kind)){try{const url=new URL(s.score_url);if(!['http:','https:'].includes(url.protocol) || url.username || url.password || (s.kind==='embedding' && (!s.score_model.trim() || !embeddingMetrics[s.score_metric || 'cosine'])) || !['input','reference'].includes(s.score_compare) || (s.score_threshold.trim() && (! /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(s.score_threshold.trim()) || !Number.isFinite(Number(s.score_threshold)) || (s.kind==='embedding' && (Number(s.score_threshold)<(embeddingMetrics[s.score_metric || 'cosine']?.min ?? Infinity) || Number(s.score_threshold)>(embeddingMetrics[s.score_metric || 'cosine']?.max ?? -Infinity))))))throw Error()}catch{return 'Configure a valid scoring endpoint, comparison, and optional threshold.'}}
    if(valueOptions[s.kind] && !Object.hasOwn(valueOptions[s.kind].options,s.kind==='example_value'?s.value_field:s.value_operation))return 'Choose a valid node operation.'
    if(s.kind==='collection_op' && !['nonempty','equals','contains'].includes(s.value_predicate))return 'Choose an item condition.'
    if(s.kind==='json_get' && s.value_path && !s.value_path.split('.').every(x=>/^(?:[A-Za-z_][A-Za-z0-9_-]*|[0-9]+)$/.test(x)))return 'Enter a dotted JSON field path.'
    if(s.kind==='text_op' && s.value_operation==='replace' && !s.value_arg)return 'Enter text to replace.'
    if(s.kind==='text_op' && s.value_operation==='substring' && (!/^\d+$/.test(s.value_arg) || (s.value_arg2 && (!/^\d+$/.test(s.value_arg2) || Number(s.value_arg2)<Number(s.value_arg)))))return 'Enter valid substring positions.'
    if(['number_compare','number_range','number_clamp'].includes(s.kind)){
      const validNumber=value=>typeof value==='string' && /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(value.trim()) && Number.isFinite(Number(value))
      if(s.kind==='number_compare' && (!['gt','gte','lt','lte','eq','neq'].includes(s.number_operator) || !validNumber(s.number_target)))return 'Configure a comparison and a finite number.'
      if(['number_range','number_clamp'].includes(s.kind) && (!validNumber(s.number_min) || !validNumber(s.number_max) || Number(s.number_min)>Number(s.number_max)))return 'Enter a valid minimum and maximum for the number range.'
    }
    if(s.kind==='number_math' && (!mathOperations[s.math_operation] || (mathOperations[s.math_operation].operand && s.math_input!=='connected' && (!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(s.math_operand.trim()) || !Number.isFinite(Number(s.math_operand))))))return 'Choose a math operation and enter a finite operand.'
    if(s.kind==='list'){try{if(!Array.isArray(JSON.parse(s.constant)))throw Error()}catch{return 'Enter a valid JSON array in the List constant node.'}}
    if(s.kind==='number' && (!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(s.constant.trim()) || !Number.isFinite(Number(s.constant))))return 'Enter a finite number.'
    if(s.kind==='api' && s.api_provider){const fields=readPresetFields(s);if(fields.modelEditable && !fields.model.trim())return 'Choose a model in the API node settings.';if(s.api_url.includes('YOUR_MODEL') || /\"model\"\s*:\s*\"YOUR_MODEL\"/.test(s.api_body))return 'Choose a model in the API node settings.'}
    if(s.kind==='api'){try{const url=new URL(s.api_url);if(!['http:','https:'].includes(url.protocol) || url.username || url.password)throw Error();if(s.api_method==='POST')JSON.parse(s.api_body);if(!s.api_expression.trim())throw Error()}catch{return 'Configure a valid API URL, JSON body, and response expression.'}}
  }
  return graphProblem(cleanDefinition.value)
})
const shownDefinition=cleanDefinition
const shownResults=results
const summary=computed(()=>shownDefinition.value.steps.map((step,index)=>{
  const counts={};for(const side of (hasBase.value?['base','adapter']:['adapter'])){const rows=(shownResults.value||[]).map(row=>row[side]?.[index]).filter(Boolean);const state={pass:0,fail:0,error:0,skipped:0,metric:0,mean:null};for(const c of rows)if(Object.hasOwn(state,c.status))state[c.status]++;const numbers=rows.filter(c=>c.status==='metric' && Number.isFinite(c.value)).map(c=>c.value);if(numbers.length)state.mean=numbers.reduce((a,b)=>a+b,0)/numbers.length;counts[side]=state}return {step,counts}
}))
const finalResult=(row,side='adapter')=>resultFor(shownDefinition.value,row?.[side])
const finalCounts=computed(()=>({adapter:resultCounts(shownDefinition.value,shownResults.value,'adapter'),base:resultCounts(shownDefinition.value,shownResults.value,'base')}))
const advisory=(row)=>advisoryResults(shownDefinition.value,row?.adapter)
const resultName=computed(()=>shownDefinition.value.steps.find(step=>step.kind==='result')?.name || 'Result')
const filteredRows=computed(()=>(shownResults.value || []).filter(row=>filter.value==='all' || finalResult(row).status===filter.value))
const resultPages=computed(()=>Math.max(1,Math.ceil(filteredRows.value.length/20)))
const visibleRows=computed(()=>filteredRows.value.slice((resultsPage.value-1)*20,resultsPage.value*20))
const exampleMap=computed(()=>new Map(examples.value.map(item=>[item.example_id,item])))
const statusText=c=>c?.status==='metric' ? `Measured: ${c.value}` : ({pass:'Passed',fail:'Failed',error:'Error',skipped:'Skipped'}[c?.status] || 'Unavailable')
const outputPreview=row=>String(exampleMap.value.get(row.example_id)?.output || 'Output unavailable').replace(/\s+/g,' ').slice(0,160)
function newStep(kind){const provider=kind.startsWith('api_') ? kind.slice(4) : '',preset=inferencePresets[provider];if(preset)kind='api';const base={id:`v${Date.now()}_${++serial}`,kind,name:preset?.label || kinds.find(x=>x[0]===kind)?.[1] || 'Validator'};if(['required','type','nonempty'].includes(kind))base.path='';if(kind==='type')base.value_type='string';if(kind==='regex'){base.pattern='';base.flags='i'}if(kind==='expression'){base.expression='';base.requires_json=false}if(kind==='string')base.constant='';if(kind==='number')base.constant='0';if(kind==='list')base.constant='[]';if(valueNodeKinds.includes(kind))Object.assign(base,valueDefaults[kind]);if(kind==='boolean')base.constant=true;if(kind==='number_math'){base.math_operation='multiply';base.math_operand='1';base.math_input='fixed'}if(kind==='number_compare'){base.number_operator='gte';base.number_target='0.8'}if(['number_range','number_clamp'].includes(kind)){base.number_min='0';base.number_max='1'}if(kind==='embedding'){base.score_url='http://localhost:11434/api/embed';base.score_model='embeddinggemma';base.score_metric='cosine';base.score_compare='reference';base.score_threshold=''}if(kind==='cross_encoder'){base.score_url='http://localhost:8080/rerank';base.score_compare='input';base.score_threshold=''}if(kind==='api'){base.api_url='';base.api_method='POST';base.api_body=JSON.stringify({model:'your-model',prompt:'Evaluate the following response. Reply PASS or FAIL.\n\n{{text}}',stream:false},null,2);base.api_expression="response.response.trim().toLowerCase() === 'pass'";if(preset){base.api_provider=provider;base.api_url=preset.url;base.api_body=preset.body;base.api_expression=preset.expression}}return base}
function graphSnapshot(){return {graph:1,source:{...source.value},steps:JSON.parse(JSON.stringify(steps.value)),edges:JSON.parse(JSON.stringify(edges.value))}}
function exportCurrent(){try{downloadGraphFile(graphSnapshot(),`${props.projectName || 'validator'}-validator`)}catch(e){error.value=e.message || 'Could not export the graph.'}}
async function importGraphFile(event){
  const file=event.target.files?.[0];event.target.value='';if(!file)return
  error.value=''
  try{
    if(file.size>GRAPH_FILE_MAX_BYTES)throw Error('Graph file must be under 256 KB.')
    const definition=decodeGraphFile(await file.text()),verified=await props.api('/validator-library/validate',{method:'POST',body:JSON.stringify({definition})})
    graphCandidate.value={definition:verified.definition,label:file.name}
  }catch(e){error.value=e.message || 'Could not import the graph.'}
}
function chooseLibraryGraph(candidate){graphLibraryOpen.value=false;graphCandidate.value=candidate}
function applyCandidate(){
  if(!graphCandidate.value)return
  const graph=toGraph(graphCandidate.value.definition);stopTest('');selectedId.value='';steps.value=graph.steps;edges.value=graph.edges;source.value=graph.source;graphCandidate.value=null;error.value=''
}
function add(kind,position,connection){if(steps.value.filter(step=>step.kind!=='result').length<20){const step=newStep(kind);const n=steps.value.length;step.x=Math.max(-5000,Math.min(5000,snapToGrid(position?.x ?? 300+(n%4)*300)));step.y=Math.max(-5000,Math.min(5000,snapToGrid(position?.y ?? 100+Math.floor(n/4)*220)));steps.value.push(step);selectedId.value=step.id;if(connection?.to)connect(step.id,connection.to,'always',null,connection.port);else if(connection?.from)connect(connection.from,step.id,connection.when,null,valuePorts(step)?.[0]?.id)}}
function connect(from,to,when,detached=null,port=null){
  try{edges.value=rewireEdges(steps.value,edges.value,from,to,when,detached,port);error.value=''}catch(e){error.value=e.message}
}

function disconnectEdge(from,to,port=null){edges.value=edges.value.filter(e=>!(e.from===from && e.to===to && (e.port || '')===(port || '')))}
function disconnect(id){edges.value=edges.value.filter(e=>e.to!==id)}
function updateNode(id,key,value){const node=steps.value.find(s=>s.id===id);if(!node)return
  if(node.kind==='number_math' && ((key==='math_input' && value==='fixed') || (key==='math_operation' && !mathOperations[value]?.operand))){edges.value=edges.value.filter(edge=>!(edge.to===id && edge.port==='operand'));if(key==='math_operation')node.math_input='fixed'}
  node[key]=value
}
function moveNode(id,position){const node=id==='source' ? source.value : steps.value.find(s=>s.id===id);if(node){node.x=Math.max(-5000,Math.min(5000,Math.round(position.x)));node.y=Math.max(-5000,Math.min(5000,Math.round(position.y)))}}
function organize(heights={}){const layout=autoLayout(steps.value,edges.value,heights);source.value=layout.source;for(const node of steps.value)Object.assign(node,layout.positions[node.id])}

function removeStep(id=selectedId.value){const index=steps.value.findIndex(s=>s.id===id);if(index<0 || steps.value[index].kind==='result')return;const removed=steps.value[index].id;steps.value.splice(index,1);edges.value=edges.value.filter(e=>e.from!==removed && e.to!==removed);selectedId.value=steps.value[Math.min(index,steps.value.length-1)]?.id || ''}
function stop(){token++;clearTimeout(timer);clearTimeout(timeout);if(worker){worker.terminate();worker=null}running.value=false}
function run(){
  stop();error.value='';analysisState.value=''
  if(examplesLoading.value || validation.value || !examples.value.length || (hasApi.value && (!apiApproved.value || missingKeys.value)))return
  const runToken=token;running.value=true;progress.value=null
  const definition=JSON.parse(JSON.stringify(cleanDefinition.value))
  worker=new Worker(new URL('./validator-worker.js',import.meta.url),{type:'module'})
  worker.onmessage=async event=>{if(runToken!==token)return;if(event.data.progress){progress.value=event.data.progress;return}clearTimeout(timeout);worker.terminate();worker=null;if(event.data.error){running.value=false;error.value=event.data.error;return}const calculated=event.data.results;results.value=calculated;analysisState.value='Saving results…';try{await props.api(analysisPath.value,{method:'POST',body:JSON.stringify({name:`Project validator · revision ${revision.value}`,definition,results:calculated,result_hash:analysisHash.value})});if(runToken===token)analysisState.value='Saved for this evaluation'}catch(e){if(runToken===token)analysisState.value=`Results could not be saved: ${e.message}`}finally{if(runToken===token)running.value=false}}
  worker.onerror=()=>{if(runToken!==token)return;stop();error.value='The isolated validator engine could not start. Try again.'}
  timeout=setTimeout(()=>{if(runToken!==token)return;stop();error.value=hasApi.value ? 'Analysis timed out. Try fewer examples or check the API service.' : 'Analysis timed out. Simplify the expression or regular expression and try again.'},hasApi.value ? Math.min(3600000,30000+examples.value.length*(hasBase.value?2:1)*steps.value.filter(step=>['api','embedding','cross_encoder'].includes(step.kind)).length*61000) : 30000)
  worker.postMessage({definition,evaluation:JSON.parse(JSON.stringify({...props.evaluation,examples:examples.value})),credentials:{...apiKeys.value}})
}
function stopTest(message='Test stopped.'){
  testToken++;clearTimeout(testTimer);clearTimeout(testDeadline);testWorker?.terminate();testWorker=null
  testState.value={...testState.value,running:false,waiting:false,node:'',edges:[],message}
}
function advanceTest(){
  if(!testWorker || !testState.value.waiting)return
  testState.value.waiting=false;testState.value.message='Running the current node…'
  const current=testToken;clearTimeout(testDeadline);testDeadline=setTimeout(()=>{if(current!==testToken)return;stopTest('');testState.value.error='The node took too long. Check its expression or service.'},65000)
  testWorker.postMessage({continue:true})
}
function startTest(){
  selectedId.value='source';stopTest('')
  testState.value={running:false,waiting:false,message:'',error:'',node:'',edges:[],checks:{}}
  if(validation.value){testState.value.error=validation.value;return}
  if(!testDraft.value.output.trim()){testState.value.error='Enter a sample response in the Model Output node.';return}
  if(missingTestKeys.value){testState.value.error='Enter the API keys required by this graph.';return}
  const current=testToken;testState.value.running=true;testState.value.message='Preparing your test…'
  testWorker=new Worker(new URL('./validator-worker.js',import.meta.url),{type:'module'})
  testWorker.onmessage=event=>{
    if(current!==testToken)return
    const trace=event.data.trace
    if(trace){
      if(trace.phase==='before'){
        clearTimeout(testDeadline);testState.value.node=trace.id;testState.value.edges=trace.edges;testState.value.waiting=true
        const name=steps.value.find(item=>item.id===trace.id)?.name || 'node'
        testState.value.message=testDraft.value.speed==='manual' ? `Ready: ${name}. Choose Next step.` : `Next: ${name}`
        if(testDraft.value.speed!=='manual')testTimer=setTimeout(advanceTest,{instant:0,fast:300,normal:1000,slow:2000}[testDraft.value.speed] ?? 1000)
      }else{clearTimeout(testDeadline);testState.value.checks={...testState.value.checks,[trace.id]:trace.check};if(trace.active)testState.value.message=`${steps.value.find(item=>item.id===trace.id)?.name || 'Node'}: ${trace.check.message || trace.check.status}`}
      return
    }
    if(event.data.progress)return
    if(event.data.error){stopTest('');testState.value.error=event.data.error;return}
    stopTest('Test complete. Select a node to inspect its result.')
  }
  testWorker.onerror=()=>{if(current!==testToken)return;stopTest('');testState.value.error='The isolated validator engine could not start.'}
  testWorker.postMessage({trace:true,definition:JSON.parse(JSON.stringify(cleanDefinition.value)),evaluation:{examples:[{example_id:1,input:testDraft.value.input,output:testDraft.value.output,reference:testDraft.value.reference}]},credentials:{...testDraft.value.keys}})
}
const missingTestKeys=computed(()=>requiredProviders.value.some(item=>!testDraft.value.keys[item.id]?.trim()))
function schedule(){
  if(props.library){
    if(!draftReady.value)return
    dirty++;saveError.value='';saveState.value='Saving…';clearTimeout(saveTimer);saveTimer=setTimeout(flushDraft,600)
  }else{if(!draftReady.value || examplesLoading.value)return;stop();results.value=null;timer=setTimeout(run,350)}
}
async function flushDraft(){
  clearTimeout(saveTimer)
  if(saveInFlight || !draftReady.value || dirty<=persisted)return
  saveInFlight=true
  try{
    while(dirty>persisted){
      const sent=dirty,definition={graph:1,source:{...source.value},steps:JSON.parse(JSON.stringify(steps.value)),edges:JSON.parse(JSON.stringify(edges.value))}
      const saved=await props.api(`/projects/${props.projectId}/validator`,{method:'PUT',body:JSON.stringify({revision:revision.value,definition}),keepalive:true})
      revision.value=saved.revision;persisted=sent
    }
    saveState.value='Saved';saveError.value=''
  }catch(e){saveState.value='Not saved';saveError.value=e.message}
  finally{saveInFlight=false}
}
async function loadEvaluation(){
  examplesLoading.value=true;error.value='';analysisState.value=''
  try{
    const endpoint=`/projects/${props.projectId}/tasks/${props.taskId}/examples`
    const {examples:loaded,hash,total}=await loadEvaluationExamples(props.api,endpoint)
    if(disposed)return
    examples.value=loaded;analysisHash.value=hash
    const list=await props.api(analysisPath.value)
    const candidates=(list.analyses || []).filter(item=>item.result_hash===hash && item.name?.startsWith('Project validator · revision ')).slice(0,10)
    const signature=definitionSignature(cleanDefinition.value)
    for(const candidate of candidates){
      const saved=await props.api(`${analysisPath.value}/${candidate.id}`)
      if(disposed)return
      if(saved.engine_version==='llmtron-validator-graph-v1/quickjs-0.31.0' && definitionSignature(saved.definition)===signature && Array.isArray(saved.results) && saved.results.length===total && saved.results.every((row,i)=>row.example_id===loaded[i].example_id)){
        results.value=saved.results;analysisState.value='Saved for this evaluation';return
      }
    }
    analysisState.value=candidates.length ? 'Validator changed · run checks again' : ''
    if(!validation.value && !hasApi.value){examplesLoading.value=false;schedule()}
  }catch(e){if(!disposed)error.value=e.message || 'Could not load evaluation results.'}
  finally{if(!disposed)examplesLoading.value=false}
}
async function loadValidator(){
  try{
    const data=await props.api(`/projects/${props.projectId}/validator`)
    if(disposed)return
    const graph=toGraph(data.definition);steps.value=graph.steps;edges.value=graph.edges;source.value=graph.source;revision.value=data.revision;dirty=0;persisted=0;saveError.value=''
    await nextTick();if(disposed)return;draftReady.value=true;saveState.value='Saved'
    if(!props.library)await loadEvaluation()
  }catch(e){if(!disposed){saveState.value='Could not load';saveError.value=e.message}}
}
watch(()=>[testDraft.value.input,testDraft.value.output,testDraft.value.reference],()=>{if(!testState.value.running && Object.keys(testState.value.checks).length)testState.value={running:false,waiting:false,message:'Sample changed; run the test again.',error:'',node:'',edges:[],checks:{}}})
watch(filter,()=>{expanded.value=[];resultsPage.value=1})
watch(resultsPage,()=>{expanded.value=[]})
watch([steps,edges,source],()=>{if(testState.value.running)stopTest('Graph changed; run the test again.');else if(Object.keys(testState.value.checks).length)testState.value={running:false,waiting:false,message:'Graph changed; run the test again.',error:'',node:'',edges:[],checks:{}};if(selectedId.value && selectedId.value!=='source' && !steps.value.some(step=>step.id===selectedId.value))selectedId.value='';schedule()},{deep:true})

onMounted(loadValidator)
onBeforeUnmount(()=>{stopTest('');testDraft.value.keys={};apiKeys.value={};clearTimeout(saveTimer);if(props.library && dirty>persisted)void flushDraft();disposed=true;stop()})

</script>
<template>
<section class="validator-workbench" :class="{'validator-workbench--library': library}">
  <div v-if="!library" class="validator-workbench__heading"><div><p class="eyebrow">PROJECT VALIDATOR</p><h3>Evaluation checks</h3><p>Revision {{ revision }} · entire evaluation<span v-if="analysisState"> · {{ analysisState }}</span></p></div></div>
  <p v-if="error" role="alert" class="validator-workbench__error">{{ error }}</p>
  <p v-if="saveError" role="alert" class="validator-workbench__error">{{ saveError }} <button v-if="library && draftReady && !saveError.includes('another tab')" type="button" class="underline" @click="flushDraft">Retry</button><button v-else-if="saveError.includes('another tab')" type="button" class="underline" @click="draftReady=false;loadValidator()">Reload and discard local edits</button><button v-else-if="!draftReady" type="button" class="underline" @click="loadValidator">Retry</button></p>
  <template v-if="draftReady">
    <template v-if="library">
      <input ref="importInput" type="file" accept=".json,application/json" hidden @change="importGraphFile"/>
      <div class="validator-editor" :class="{'validator-editor--inspecting':selectedStep}"><ValidatorFlow :project-name="projectName" :save-state="saveState" :source="source" :steps="steps" :edges="edges" :selected-id="selectedId" :kinds="kinds" :test-output="testDraft.output" :test-state="testState" @graph-library="graphLibraryOpen=true" @export-graph="exportCurrent" @import-graph="importInput?.click()" @test-output="testDraft.output=$event" @test-play="startTest" @select="selectedId=$event" @connect="connect" @disconnect="disconnect" @disconnect-edge="disconnectEdge" @move="moveNode" @update="updateNode" @organize="organize" @add="add" @remove="removeStep"/>
      <Transition name="inspector-slide"><ValidatorInspector v-if="selectedStep" :node="selectedStep" :needs-parse="needsParseWarning" @update="updateNode" @close="selectedId=''">
        <template #source-test><ValidatorTestPanel :api="api" :project-id="projectId" :draft="testDraft" :state="testState" :validation="validation" :providers="requiredProviders" :has-external="hasApi" @start="startTest" @next="advanceTest" @stop="stopTest()"/></template>
        <template #credentials><template v-if="credentialRequirements([selectedStep]).length"><ValidatorCredentials :api="api" :project-id="projectId" :requirements="credentialRequirements([selectedStep])" :values="testDraft.keys" :disabled="testState.running"/><p class="inspector-section__hint">Use a saved account key for graph tests, evaluations, and chat. Keys are not saved with the node.</p></template></template>
        <template #test-result><div v-if="testState.checks[selectedId]" class="validator-test__status"><strong>{{ testState.checks[selectedId].status }}</strong> · {{ testState.checks[selectedId].message }}<span v-if="testState.checks[selectedId].value!==undefined"> · {{ testState.checks[selectedId].value }}</span></div></template>
      </ValidatorInspector></Transition></div>
    </template>
    <ValidatorLibraryDialog v-if="library && graphLibraryOpen" :api="api" :definition="graphSnapshot()" @close="graphLibraryOpen=false" @load="chooseLibraryGraph"/>
    <StandardDialog v-if="library && graphCandidate" title="Replace project graph?" eyebrow="Import graph" @close="graphCandidate=null"><div class="graph-import-confirm"><p>Loading <strong>{{ graphCandidate.label }}</strong> replaces this project’s current validator and saves the imported graph here.</p><p>{{ graphCandidate.definition.steps.length }} nodes · {{ graphCandidate.definition.edges.length }} connections</p><p>Review any expressions, API addresses, and request bodies before running checks. Graphs may contain service settings.</p></div><template #actions><button type="button" class="btn-secondary" @click="graphCandidate=null">Cancel</button><button type="button" class="btn-primary" @click="applyCandidate">Replace graph</button></template></StandardDialog>
    <div v-if="!library && hasApi && !validation" class="validator-workbench__notice validator-api-consent"><div><strong>External validation</strong><p>Checks may send evaluation inputs, outputs, and references from your browser to the configured services. Saved keys are private to your account and are not included in the graph.</p><ValidatorCredentials :api="api" :project-id="projectId" :requirements="requiredProviders" :values="apiKeys"/><p v-if="requiredProviders.some(item=>item.id==='claude')">Claude browser access may depend on your Anthropic organization settings.</p></div><label class="validator-api-consent__approval"><input v-model="apiApproved" type="checkbox"/> Allow these requests</label></div>
    <p v-if="!library && examplesLoading" role="status" class="text-xs text-[#aaa3b3]">Loading evaluation examples…</p><p v-if="!library && validation" class="text-xs text-[#aaa3b3]">{{ validation }} <RouterLink :to="`/projects/${projectId}/validator`" class="text-violet-300 underline">Edit validator</RouterLink></p><p v-else-if="!library && running" role="status" class="text-xs text-[#aaa3b3]">Analyzing saved outputs<span v-if="progress"> · {{ progress.completed }} / {{ progress.total }} examples</span>…</p>

  </template>
  <template v-if="shownResults">
    <div class="validator-overview">
      <div><strong>Validator results</strong><p>{{ resultName }} · {{ shownResults.length }} examples</p></div>
      <div v-for="side in (hasBase ? ['base','adapter'] : ['adapter'])" :key="side" class="validator-overview__side">
        <span>{{ hasBase ? (side==='base' ? 'Starting model' : 'Adapter') : 'Model' }}</span>
        <strong><span class="validator-overview__passed">{{ finalCounts[side].pass }} passed</span><span aria-hidden="true"> · </span><span class="validator-overview__failed">{{ finalCounts[side].fail }} failed</span></strong>
        <small v-if="finalCounts[side].error || finalCounts[side].skipped || finalCounts[side].metric || finalCounts[side].unavailable">{{ finalCounts[side].error + finalCounts[side].skipped + finalCounts[side].metric + finalCounts[side].unavailable }} other outcomes</small>
      </div>
    </div>
    <div class="validator-result-heading"><h4>Examples <span>{{ filteredRows.length }}</span></h4><label class="label"><span class="sr-only">Filter by {{ hasBase ? 'adapter' : 'model' }} result</span><select v-model="filter" class="field"><option value="all">All examples</option><option value="pass">Passed</option><option value="fail">Failed</option><option value="error">Error</option><option value="skipped">Skipped</option><option value="metric">Measured</option><option value="unavailable">Unavailable</option></select></label></div>
    <p v-if="!visibleRows.length" class="text-xs text-[#aaa3b3]">No examples match this filter.</p>
    <UiAccordion v-for="(row,index) in visibleRows" :key="`${row.example_id}-${index}`" :title="`Example #${row.example_id}`" :description="outputPreview(row)" @toggle="$event.target.open ? expanded.push(index) : expanded=expanded.filter(x=>x!==index)">
      <template #summary><div class="validator-result-badges"><span v-if="hasBase" class="validator-result-badge" :class="`validator-result-badge--${finalResult(row,'base').status}`">Base · {{ statusText(finalResult(row,'base')) }}</span><span class="validator-result-badge" :class="`validator-result-badge--${finalResult(row).status}`">{{ hasBase ? 'Adapter · ' : '' }}{{ statusText(finalResult(row)) }}</span><span v-for="item in advisory(row)" :key="item.step.id" class="validator-result-badge validator-result-badge--advisory" :class="`validator-result-badge--${item.check.status}`" :title="item.check.message">{{ item.step.name }} · {{ statusText(item.check) }}</span></div></template>
      <template v-if="expanded.includes(index)"><div v-if="exampleMap.get(row.example_id)" class="validator-example"><p><strong>Input</strong> {{ exampleMap.get(row.example_id).input }}</p><p v-if="hasBase"><strong>Starting model</strong> {{ exampleMap.get(row.example_id).base?.output }}</p><p><strong>{{ hasBase ? 'Adapter' : 'Model output' }}</strong> {{ exampleMap.get(row.example_id).output }}</p></div><details class="validator-check-details"><summary>Inspect individual checks</summary><div v-for="(step,i) in shownDefinition.steps" :key="step.id" class="validator-example__checks"><strong>{{ step.name }}</strong><p v-if="hasBase">Starting model: {{ statusText(row.base?.[i]) }}<span v-if="row.base?.[i]?.message"> · {{ row.base[i].message }}</span></p><p>{{ hasBase ? 'Adapter' : 'Model' }}: {{ statusText(row.adapter?.[i]) }}<span v-if="row.adapter?.[i]?.message"> · {{ row.adapter[i].message }}</span></p></div></details></template>
    </UiAccordion>
    <div v-if="resultPages>1" class="comparison-review__navigation"><button type="button" class="btn-secondary" :disabled="resultsPage<=1" @click="resultsPage--">Previous</button><span>Page {{ resultsPage }} of {{ resultPages }}</span><button type="button" class="btn-secondary" :disabled="resultsPage>=resultPages" @click="resultsPage++">Next</button></div>
    <details class="validator-check-details"><summary>Check breakdown and graph definition</summary><div class="validator-summary"><div v-for="item in summary" :key="item.step.id" class="validator-summary__item"><div><p class="text-sm font-semibold">{{ item.step.name }}</p><p class="mt-1 text-xs text-[#aaa3b3]">{{ kinds.find(k=>k[0]===item.step.kind)?.[1] }}</p></div><div v-for="side in (hasBase ? ['base','adapter'] : ['adapter'])" :key="side" class="validator-summary__counts"><strong>{{ hasBase ? (side==='base' ? 'Starting model' : 'Adapter') : 'Model' }}</strong><span>{{ item.counts[side].pass }} passed · {{ item.counts[side].fail }} failed</span><span v-if="item.counts[side].error || item.counts[side].skipped">{{ item.counts[side].error }} errors · {{ item.counts[side].skipped }} skipped</span><span v-if="item.counts[side].metric">{{ item.counts[side].metric }} measured · mean {{ Number(item.counts[side].mean.toPrecision(5)) }}</span></div></div></div><details class="run-loss-table"><summary>Graph definition · revision {{ revision }}</summary><pre class="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-[#111018] p-3 text-xs">{{ JSON.stringify(shownDefinition,null,2) }}</pre></details></details>
  </template>
</section>
</template>
