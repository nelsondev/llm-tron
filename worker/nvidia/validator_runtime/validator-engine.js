import { getQuickJS } from 'quickjs-emscripten'
import { valuePorts, computeValueNode } from './validator-values.js'
import { embeddingMetrics, mathOperations } from './validator-math.js'
import { requestHeaders } from './inference-presets.js'

function fieldAt(root,path){
  let value=root
  for(const key of path.split('.')){
    if(value===null || typeof value!=='object' || !Object.hasOwn(value,key))return {exists:false}
    value=value[key]
  }
  return {exists:true,value}
}
function kindOf(value){return value===null?'null':Array.isArray(value)?'array':typeof value}
function result(id,status,message='',value=null){return {id,status,message:String(message || '').slice(0,500),...(value===null?{}:{value})}}

async function evaluateExpression(expression, env){
  const quickjs=await getQuickJS(), runtime=quickjs.newRuntime()
  runtime.setMemoryLimit(16*1024*1024);runtime.setMaxStackSize(512*1024)
  let deadline=Infinity;runtime.setInterruptHandler(()=>Date.now()>deadline)
  const context=runtime.newContext()
  try{
    const payload=JSON.stringify(JSON.stringify(env))
    const code=`(() => { 'use strict'; globalThis.Date=undefined; Math.random=undefined; const {input,output,text,reference,value:upstreamValue,response}=JSON.parse(${payload}); const value=upstreamValue; const resultValue=(${expression}); if(typeof resultValue==='boolean') return JSON.stringify({kind:'boolean',value:resultValue}); if(typeof resultValue==='number' && Number.isFinite(resultValue)) return JSON.stringify({kind:'number',value:resultValue}); if(resultValue && typeof resultValue==='object' && typeof resultValue.pass==='boolean') return JSON.stringify({kind:'object',value:resultValue.pass,message:typeof resultValue.message==='string'?resultValue.message.slice(0,500):''}); throw new Error('Return a boolean, a finite number, or {pass, message}.'); })()`
    deadline=Date.now()+100
    const evaluated=context.evalCode(code)
    if(evaluated.error){const err=context.dump(evaluated.error);evaluated.error.dispose();throw Error(err?.message || String(err))}
    const raw=context.getString(evaluated.value);evaluated.value.dispose();return JSON.parse(raw)
  } finally {context.dispose();runtime.dispose()}
}

async function evaluateSide(steps, example, text, initial={parsed:false,output:text}){
  let {parsed,output,value:upstreamValue=null}=initial, checks=[]
  for(const step of steps){
    try{
      if(step.kind==='parse_json'){
        try{output=JSON.parse(text);parsed=true;checks.push(result(step.id,'pass','Valid JSON'))}
        catch {parsed=false;output=text;checks.push(result(step.id,'fail','Output is not valid JSON'))}
      } else if(['required','type','nonempty'].includes(step.kind)){
        if(!parsed){checks.push(result(step.id,'skipped','Requires a successful Parse JSON step'));continue}
        const field=fieldAt(output,step.path)
        if(step.kind==='required'){checks.push(result(step.id,field.exists?'pass':'fail',field.exists?'Field is present':`Missing ${step.path}`));continue}
        if(!field.exists){checks.push(result(step.id,'fail',`Missing ${step.path}`));continue}
        if(step.kind==='type'){const type=kindOf(field.value);checks.push(result(step.id,type===step.value_type?'pass':'fail',`Type: ${type}`));continue}
        const value=field.value, nonempty=typeof value==='string'?value.trim().length>0:Array.isArray(value)?value.length>0:value && typeof value==='object'?Object.keys(value).length>0:false
        checks.push(result(step.id,nonempty?'pass':'fail',nonempty?'Field is not empty':'Field is empty or not text, a list, or an object'))
      } else if(step.kind==='regex' || step.kind==='expression'){
        if(step.kind==='expression' && step.requires_json && !parsed){checks.push(result(step.id,'skipped','Requires a successful Parse JSON step'));continue}
        const expression=step.kind==='regex'?`new RegExp(${JSON.stringify(step.pattern)},${JSON.stringify(step.flags || '')}).test(text)`:step.expression
        const value=await evaluateExpression(expression,{input:example.input,output,text,reference:example.reference ?? null,value:upstreamValue})
        checks.push(value.kind==='number'?result(step.id,'metric','Measured value',value.value):result(step.id,value.value?'pass':'fail',value.message || (value.value?'Passed':'Did not pass')))
      } else checks.push(result(step.id,'error','Unsupported validator'))
    }catch(e){checks.push(result(step.id,'error',e?.message || 'Validator could not run'))}
  }
  return {checks,context:{parsed,output,value:upstreamValue}}
}
async function callApi(step,example,text,context,credentials){
  let url
  try{url=new URL(step.api_url)}catch{throw Error('Enter a valid HTTP or HTTPS API URL')}
  if(!['http:','https:'].includes(url.protocol) || url.username || url.password)throw Error('Use an HTTP or HTTPS URL without credentials')
  const variables={input:example.input ?? '',text,reference:example.reference ?? '',value:context.value ?? ''}
  const replace=(_,key)=>{const value=typeof variables[key]==='string'?variables[key]:JSON.stringify(variables[key]);return JSON.stringify(value).slice(1,-1)}
  let body
  if(step.api_method==='POST'){
    const template=step.api_body.replace(/\{\{(input|text|reference|value)\}\}/g,replace)
    try{body=JSON.stringify(JSON.parse(template))}catch{throw Error('Request body must be valid JSON; place placeholders inside JSON strings')}
    if(new TextEncoder().encode(body).length>128*1024)throw Error('Request body exceeds 128 KB')
  }
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),60000)
  try{
    const key=credentials[step.api_provider] || credentials[`node:${step.id}`]
    const headers={...(body?{'Content-Type':'application/json'}:{}),...requestHeaders(step.api_provider,url,key,step.auth_mode)}
    const response=await fetch(url.href,{method:step.api_method,headers,body,mode:'cors',credentials:'omit',redirect:'error',signal:controller.signal})
    if(!response.ok)throw Error(`API returned HTTP ${response.status}`)
    const reader=response.body?.getReader(),chunks=[];let size=0
    if(reader){while(true){const part=await reader.read();if(part.done)break;size+=part.value.byteLength;if(size>1024*1024){await reader.cancel();throw Error('API response exceeds 1 MB')}chunks.push(part.value)}}
    const buffer=new Uint8Array(size);let offset=0;for(const chunk of chunks){buffer.set(chunk,offset);offset+=chunk.byteLength}
    let data;try{data=JSON.parse(new TextDecoder().decode(buffer))}catch{throw Error('API must return JSON')}
    const checked=await evaluateExpression(step.api_expression,{input:example.input,output:context.output,text,reference:example.reference ?? null,value:context.value ?? null,response:data})
    return {data,checked}
  }catch(e){if(e?.name==='AbortError')throw Error('API request timed out after 60 seconds');if(e instanceof TypeError)throw Error('Could not reach API. Check the URL, browser CORS and HTTPS settings.');throw e}
  finally{clearTimeout(timeout)}
}
async function semanticScore(step,example,text,credentials){
  const comparison=step.score_compare==='reference' ? example.reference : example.input
  if(typeof comparison!=='string' || !comparison.trim() || !text.trim())return null
  let url;try{url=new URL(step.score_url)}catch{throw Error('Enter a valid scoring endpoint')}
  if(!['http:','https:'].includes(url.protocol) || url.username || url.password)throw Error('Use an HTTP or HTTPS URL without credentials')
  const payload=step.kind==='embedding' ? {model:step.score_model,input:[comparison,text],truncate:false} : {query:comparison,texts:[text],raw_scores:false}
  const body=JSON.stringify(payload);if(new TextEncoder().encode(body).length>128*1024)throw Error('Scoring request exceeds 128 KB')
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),60000)
  try{
    const response=await fetch(url.href,{method:'POST',headers:{'Content-Type':'application/json',...requestHeaders(null,url,credentials[`node:${step.id}`],step.auth_mode)},body,mode:'cors',credentials:'omit',redirect:'error',signal:controller.signal})
    if(!response.ok)throw Error(`Scoring service returned HTTP ${response.status}`)
    const reader=response.body?.getReader(),chunks=[];let size=0
    if(reader){while(true){const part=await reader.read();if(part.done)break;size+=part.value.byteLength;if(size>1024*1024){await reader.cancel();throw Error('Scoring response exceeds 1 MB')}chunks.push(part.value)}}
    const buffer=new Uint8Array(size);let offset=0;for(const chunk of chunks){buffer.set(chunk,offset);offset+=chunk.byteLength}
    let data;try{data=JSON.parse(new TextDecoder().decode(buffer))}catch{throw Error('Scoring service must return JSON')}
    if(step.kind==='cross_encoder'){
      const entry=Array.isArray(data)?data.find(item=>item?.index===0):null
      if(typeof entry?.score!=='number' || !Number.isFinite(entry.score))throw Error('Rerank service returned an invalid score')
      return entry.score
    }
    const vectors=data?.embeddings
    if(!Array.isArray(vectors) || vectors.length!==2 || !Array.isArray(vectors[0]) || !Array.isArray(vectors[1]) || !vectors[0].length || vectors[0].length!==vectors[1].length)throw Error('Embedding service returned invalid vectors')
    let dot=0,a=0,b=0,distance=0;for(let i=0;i<vectors[0].length;i++){const x=vectors[0][i],y=vectors[1][i];if(typeof x!=='number' || typeof y!=='number' || !Number.isFinite(x) || !Number.isFinite(y))throw Error('Embedding service returned invalid vectors');dot+=x*y;a+=x*x;b+=y*y;distance+=(x-y)*(x-y)}
    if(!Number.isFinite(dot) || !Number.isFinite(a) || !Number.isFinite(b) || !Number.isFinite(distance))throw Error('Embedding service returned invalid vectors')
    const metric=step.score_metric || 'cosine'
    if(metric==='dot')return dot
    if(metric==='euclidean')return Math.sqrt(distance)
    if(!a || !b || !['cosine','cosine_distance'].includes(metric))throw Error('Cosine requires nonzero embedding vectors')
    const cosine=Math.max(-1,Math.min(1,dot/Math.sqrt(a)/Math.sqrt(b)))
    return metric==='cosine_distance'?1-cosine:cosine
  }catch(e){if(e?.name==='AbortError')throw Error('Scoring request timed out after 60 seconds');if(e instanceof TypeError)throw Error('Could not reach scoring service. Check the URL, browser CORS and HTTPS settings.');throw e}finally{clearTimeout(timeout)}
}
async function evaluateGraph(definition,example,text,credentials,onTrace){
  const nodes=new Map(definition.steps.map(step=>[step.id,step])),incoming=new Map(),done=new Map(),visiting=new Set()
  for(const edge of definition.edges){if(!incoming.has(edge.to))incoming.set(edge.to,[]);incoming.get(edge.to).push(edge)}
  async function visit(id){
    if(done.has(id))return done.get(id)
    if(visiting.has(id))throw Error('Connections cannot form a cycle')
    const step=nodes.get(id),edges=incoming.get(id);if(!step || !edges?.length)throw Error('Connect every node to the model output')
    visiting.add(id)
    const parents=[]
    for(const edge of edges){
      if(edge.from==='source')parents.push({active:true,context:{parsed:false,output:text},check:null})
      else {const parent=await visit(edge.from);parents.push({...parent,active:parent.active && (edge.when==='always' || parent.check.status===edge.when)})}
    }
    let context={...(parents.find(p=>p.context.parsed)?.context || parents[0].context)}, active=parents.every(p=>p.active), check, data
    if(step.kind==='choose'){const conditionIndex=edges.findIndex(e=>e.port==='condition'),condition=parents[conditionIndex];if(condition){const branch=condition.check?.status==='metric'?condition.check.value:(typeof condition.data==='boolean'?condition.data:condition.check?.status==='pass'?true:condition.check?.status==='fail'?false:undefined);const selected=edges.findIndex(e=>e.port===(branch?'yes':'no'));active=condition.active && selected>=0 && parents[selected].active}}
    if(parents[0].data!==undefined)context.value=parents[0].data
    if(active && onTrace)await onTrace({phase:'before',id,edges:edges.filter((edge,index)=>parents[index].active).map(edge=>({from:edge.from,to:edge.to,when:edge.when,...(edge.port?{port:edge.port}:{})}))})
    if(!active)check=result(id,'skipped','Branch was not taken')
    else if(valuePorts(step) && step.kind!=='number_math'){
      try{
        const inputs={};for(let i=0;i<edges.length;i++){
          const edge=edges[i],parent=parents[i]
          if(step.kind==='choose' && ['yes','no'].includes(edge.port))continue
          if(edge.from!=='source'){
            if(parent.check?.status==='error')throw Error(`Input ${edge.port} has an error`)
            if(parent.check?.status==='skipped'){check=result(id,'skipped',`Input ${edge.port} was skipped`);break}
          }
          inputs[edge.port]=edge.from==='source'?null:edge.when==='pass'?true:edge.when==='fail'?false:parent.check?.status==='metric'?parent.check.value:parent.data!==undefined?parent.data:parent.check?.status==='pass'?true:parent.check?.status==='fail'?false:undefined
        }
        if(!check && step.kind==='choose'){
          const chosen=inputs.condition?'yes':'no',index=edges.findIndex(edge=>edge.port===chosen),parent=parents[index],edge=edges[index]
          if(parent.check?.status==='error')throw Error(`Input ${chosen} has an error`)
          if(parent.check?.status==='skipped')check=result(id,'skipped',`Input ${chosen} was skipped`)
          else inputs[chosen]=edge.when==='pass'?true:edge.when==='fail'?false:parent.check?.status==='metric'?parent.check.value:parent.data!==undefined?parent.data:parent.check?.status==='pass'?true:parent.check?.status==='fail'?false:undefined
        }
        if(!check){const computed=computeValueNode(step,inputs,example,text);if(computed.skipped)check=result(id,'skipped',computed.skipped);else{data=computed.value;if(data===undefined)throw Error('The input value is unavailable');if(typeof data==='number'){if(!Number.isFinite(data))throw Error('The result must be finite');check=result(id,'metric','Numeric value',data)}else if(typeof data==='boolean')check=result(id,data?'pass':'fail',data?'True':'False');else check=result(id,'pass',Array.isArray(data)?`List: ${data.length} items`:data===null?'Null value':typeof data==='string'?'Text value':'JSON value')}}
      }catch(e){check=result(id,'error',e?.message || 'Could not compute value')}
    }
    else if(step.kind==='string'){data=step.constant;check=result(id,'pass','Text value')}
    else if(step.kind==='list'){try{data=JSON.parse(step.constant);if(!Array.isArray(data))throw Error();check=result(id,'pass',`List: ${data.length} items`)}catch{check=result(id,'error','Enter a valid JSON array')}}
    else if(step.kind==='number'){data=Number(step.constant);check=Number.isFinite(data)?result(id,'metric','Number value',data):result(id,'error','Enter a finite number')}
    else if(step.kind==='boolean'){data=step.constant;check=result(id,data?'pass':'fail',data?'True':'False')}
    else if(['embedding','cross_encoder'].includes(step.kind)){try{const score=await semanticScore(step,example,text,credentials);if(score===null)check=result(id,'skipped','Comparison text or model output is missing');else{data=score;const metric=step.kind==='embedding'?embeddingMetrics[step.score_metric || 'cosine']:null,label=metric?.label || 'Cross-encoder score',formatted=Number(score.toPrecision(5));if(!step.score_threshold.trim())check=result(id,'metric',label,score);else{const threshold=Number(step.score_threshold),lower=!!metric?.lower;check=result(id,(lower?score<=threshold:score>=threshold)?'pass':'fail',`${label}: ${formatted} (${lower?'maximum':'minimum'} ${threshold})`)}}}catch(e){check=result(id,'error',e?.message || 'Scoring request failed')}}
    else if(step.kind==='number_math'){
      const first=edges.findIndex(edge=>!edge.port),second=edges.findIndex(edge=>edge.port==='operand'),primary=parents[first],previous=primary?.check,number=previous?.status==='metric'?previous.value:primary?.data,operation=mathOperations[step.math_operation]
      if(previous?.status==='error')check=result(id,'error','Upstream check failed with an error')
      else if(previous?.status==='skipped')check=result(id,'skipped','Upstream check was skipped')
      else if(typeof number!=='number' || !Number.isFinite(number))check=result(id,'error','A finite numeric input is required')
      else if(!operation)check=result(id,'error','Choose a valid math operation')
      else {
        const raw=step.math_operand,connected=operation.operand && step.math_input==='connected',other=parents[second],operand=connected ? (other?.check?.status==='metric'?other.check.value:other?.data) : Number(raw)
        if(connected && other?.check?.status==='error')check=result(id,'error','Operand input has an error')
        else if(connected && other?.check?.status==='skipped')check=result(id,'skipped','Operand input was skipped')
        else if(operation.operand && (connected ? typeof operand!=='number' || !Number.isFinite(operand) : typeof raw!=='string' || !raw.trim() || !Number.isFinite(operand)))check=result(id,'error',connected?'Operand input must be a finite number':'Enter a finite operand')
        else {
          const operations={add:()=>number+operand,subtract:()=>number-operand,multiply:()=>number*operand,divide:()=>number/operand,power:()=>number**operand,minimum:()=>Math.min(number,operand),maximum:()=>Math.max(number,operand),absolute:()=>Math.abs(number),sqrt:()=>Math.sqrt(number),log:()=>Math.log(number),log10:()=>Math.log10(number),exp:()=>Math.exp(number),sin:()=>Math.sin(number),cos:()=>Math.cos(number),tan:()=>Math.tan(number),asin:()=>Math.asin(number),acos:()=>Math.acos(number),atan:()=>Math.atan(number),round:()=>Math.round(number),floor:()=>Math.floor(number),ceil:()=>Math.ceil(number)}
          const value=operations[step.math_operation]()
          if(!Number.isFinite(value))check=result(id,'error','The operation has no finite result for these values')
          else {data=value;check=result(id,'metric',operation.label,value)}
        }
      }
    }
    else if(step.kind==='number_clamp'){
      const previous=parents[0].check,number=previous?.status==='metric'?previous.value:parents[0].data,min=Number(step.number_min),max=Number(step.number_max)
      if(previous?.status==='error')check=result(id,'error','Upstream check failed with an error')
      else if(previous?.status==='skipped')check=result(id,'skipped','Upstream check was skipped')
      else if(typeof number!=='number' || !Number.isFinite(number))check=result(id,'error','A finite numeric input is required')
      else if(!String(step.number_min).trim() || !String(step.number_max).trim() || !Number.isFinite(min) || !Number.isFinite(max) || min>max)check=result(id,'error','Enter a valid number range')
      else {data=Math.min(max,Math.max(min,number));check=result(id,'metric','Clamped value',data)}
    }
    else if(['number_compare','number_range'].includes(step.kind)){
      const previous=parents[0].check,number=previous?.status==='metric'?previous.value:parents[0].data
      if(previous?.status==='error')check=result(id,'error','Upstream check failed with an error')
      else if(previous?.status==='skipped')check=result(id,'skipped','Upstream check was skipped')
      else if(typeof number!=='number' || !Number.isFinite(number))check=result(id,'error','A finite numeric input is required')
      else {
        data=number;let passed,description
        if(step.kind==='number_compare'){
          const target=Number(step.number_target),operations={gt:(a,b)=>a>b,gte:(a,b)=>a>=b,lt:(a,b)=>a<b,lte:(a,b)=>a<=b,eq:(a,b)=>a===b,neq:(a,b)=>a!==b},symbols={gt:'>',gte:'≥',lt:'<',lte:'≤',eq:'=',neq:'≠'}
          if(!String(step.number_target).trim() || !Number.isFinite(target) || !operations[step.number_operator])check=result(id,'error','Enter a valid comparison and threshold')
          else {passed=operations[step.number_operator](number,target);description=`${number} ${symbols[step.number_operator]} ${target}`}
        }else{
          const min=Number(step.number_min),max=Number(step.number_max)
          if(!String(step.number_min).trim() || !String(step.number_max).trim() || !Number.isFinite(min) || !Number.isFinite(max) || min>max)check=result(id,'error','Enter a valid number range')
          else {passed=number>=min && number<=max;description=`${number} in [${min}, ${max}]`}
        }
        if(!check)check=result(id,passed?'pass':'fail',description)
      }
    }
    else if(step.kind==='api'){try{const call=await callApi(step,example,text,context,credentials);data=call.data;check=call.checked.kind==='number'?result(id,'metric','Measured value',call.checked.value):result(id,call.checked.value?'pass':'fail',call.checked.message || (call.checked.value?'Passed':'Did not pass'))}catch(e){check=result(id,'error',e?.message || 'API request failed')}}
    else if(step.kind==='result'){
      if(parents.length===1){const parent=parents[0].check;check=parent ? result(id,parent.status,parent.message,parent.status==='metric' ? parent.value : null) : result(id,'error','Connect a check to the result')}
      else {const states=parents.map(p=>p.check?.status)
        if(states.some(status=>status==='error'))check=result(id,'error','An input check had an error')
        else if(states.some(status=>status==='skipped'))check=result(id,'skipped','An input check was skipped')
        else if(states.some(status=>!['pass','fail'].includes(status)))check=result(id,'error','Multiple results must be pass or fail checks')
        else {const passed=step.result_operation==='any' ? states.some(status=>status==='pass') : states.every(status=>status==='pass');check=result(id,passed?'pass':'fail',passed?'Condition passed':'Condition did not pass')}
      }
    }
    else if(['all','any','not'].includes(step.kind)){
      const states=parents.map(p=>p.check?.status)
      if(states.some(status=>status==='error'))check=result(id,'error','An input check had an error')
      else if(states.some(status=>status==='skipped'))check=result(id,'skipped','An input check was skipped')
      else if(states.some(status=>!['pass','fail'].includes(status)))check=result(id,'error','Logic inputs must be pass or fail checks')
      else {const passed=step.kind==='not' ? states[0]==='fail' : step.kind==='all' ? states.every(x=>x==='pass') : states.some(x=>x==='pass');check=result(id,passed?'pass':'fail',passed?'Condition passed':'Condition did not pass')}
    } else {const evaluated=await evaluateSide([step],example,text,context);check=evaluated.checks[0];context=evaluated.context;if(step.kind==='parse_json' && check.status==='pass')data=context.output}
    const state={check,context,active,data:data===undefined?context.value:data};visiting.delete(id);done.set(id,state);if(onTrace)await onTrace({phase:'after',id,check,active});return state
  }
  const checks=[];for(const step of definition.steps)checks.push((await visit(step.id)).check);return checks
}
export async function analyzeValidators(definition, evaluation, onProgress=()=>{}, credentials={}, onTrace=null){
  const examples=Array.isArray(evaluation.examples)?evaluation.examples:[]
  const hasBase=!!evaluation.base_aggregate
  const results=[]
  for(const item of examples){
    const analyze=async text=>definition.graph===1 ? evaluateGraph(definition,item,text,credentials,onTrace) : (await evaluateSide(definition.steps,item,text)).checks
    const adapter=typeof item.output==='string'?await analyze(item.output):definition.steps.map(s=>result(s.id,'error','Output unavailable'))
    const base=hasBase?(typeof item.base?.output==='string'?await analyze(item.base.output):definition.steps.map(s=>result(s.id,'error','Base output unavailable'))):null
    results.push({example_id:item.example_id,adapter,base});onProgress({completed:results.length,total:examples.length})
  }
  return results
}
