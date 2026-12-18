import { analyzeValidators } from './validator-engine.js'
import { nodeCredentialEnvName } from './inference-presets.js'
let raw=''
for await (const chunk of process.stdin){raw+=chunk;if(raw.length>2*1024*1024)throw Error('Checkpoint validation input is too large')}
const request=JSON.parse(raw)
const credentials={openai:process.env.LLM_TRON_VALIDATOR_OPENAI_KEY || '',gemini:process.env.LLM_TRON_VALIDATOR_GEMINI_KEY || '',claude:process.env.LLM_TRON_VALIDATOR_CLAUDE_KEY || ''}
for(const step of request.definition.steps || [])if(['api','embedding','cross_encoder'].includes(step.kind) && step.auth_mode && step.auth_mode!=='none')credentials[`node:${step.id}`]=process.env[nodeCredentialEnvName(step.id)] || ''
const results=await analyzeValidators(request.definition,{examples:request.examples},()=>{},credentials)
const finalIndex=request.definition.steps.findIndex(step=>step.kind==='result')
if(finalIndex<0)throw Error('Validator needs a result node')
const counts={pass:0,fail:0,metric:0,error:0,skipped:0},numbers=[]
for(const row of results){const check=row.adapter[finalIndex];if(Object.hasOwn(counts,check.status))counts[check.status]++;if(check.status==='metric' && Number.isFinite(check.value))numbers.push(check.value)}
const nodes=request.definition.steps.flatMap((step,index)=>{
  if(step.kind==='result')return []
  const counts=[0,0,0,0,0],positions={pass:0,fail:1,metric:2,error:3,skipped:4},numbers=[]
  for(const row of results){const check=row.adapter[index];if(Object.hasOwn(positions,check.status))counts[positions[check.status]]++;if(check.status==='metric' && Number.isFinite(check.value))numbers.push(check.value)}
  const mean=numbers.length?numbers.reduce((sum,value)=>sum+value/numbers.length,0):null
  return [[step.id,...counts,Number.isFinite(mean)?Number(mean.toPrecision(6)):null]]
})
const excerpt=(value,limit)=>Array.from(String(value || '').toWellFormed()).slice(0,limit).join('').replace(/[\x00-\x1f]/g,' ')
const examples=results.map((row,i)=>{const check=row.adapter[finalIndex];return {example_id:row.example_id,status:check.status,...(Number.isFinite(check.value)?{value:check.value}:{}),message:excerpt(check.message,60),output:excerpt(request.examples[i].output,100)}})
process.stdout.write(JSON.stringify({counts,mean:numbers.length?numbers.reduce((sum,value)=>sum+value/numbers.length,0):null,nodes,examples}))
