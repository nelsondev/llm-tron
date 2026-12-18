<script setup>
import {computed,onMounted,onBeforeUnmount,ref} from 'vue'
import StandardDialog from './StandardDialog.vue'
import {toGraph,graphProblem} from './validator-graph.js'
import {inferencePresets} from './inference-presets.js'
import { CheckCircleIcon, XCircleIcon, ExclamationTriangleIcon, MinusCircleIcon, ChartBarIcon, ChevronDownIcon } from '@heroicons/vue/24/outline'
const props=defineProps({projectId:{type:[String,Number],required:true},input:{type:String,default:''},output:{type:String,required:true},api:{type:Function,required:true},automatic:{type:Boolean,default:false}})
const emit=defineEmits(['close','finished'])
const graph=ref(null),loading=ref(true),running=ref(false),error=ref(''),results=ref(null),keys=ref({}),externalApproved=ref(false),needsAttention=ref(false)
let worker=null,timer,disposed=false
const external=computed(()=>graph.value?.steps.filter(s=>['api','embedding','cross_encoder'].includes(s.kind)) || [])
const providers=computed(()=>[...new Set(external.value.filter(s=>s.kind==='api' && inferencePresets[s.api_provider]?.auth).map(s=>s.api_provider))])
const problem=computed(()=>graph.value ? graphProblem(graph.value) : '')
const finalResult=computed(()=>{const resultNode=graph.value?.steps.find(s=>s.kind==='result');return results.value?.find(item=>item.id===resultNode?.id)})
const nameFor=id=>graph.value?.steps.find(node=>node.id===id)?.name || id
const statusFor=value=>({pass:'Passed',fail:'Failed',error:'Error',skipped:'Skipped',metric:'Measured'}[value] || value)
const iconFor=value=>({pass:CheckCircleIcon,fail:XCircleIcon,error:ExclamationTriangleIcon,skipped:MinusCircleIcon,metric:ChartBarIcon}[value] || MinusCircleIcon)
const checkCount=computed(()=>graph.value?.steps.filter(node=>node.kind!=='result').length || 0)
function stop(){clearTimeout(timer);worker?.terminate();worker=null;running.value=false}
function run(){
 if(!graph.value || problem.value || running.value || (external.value.length && !externalApproved.value) || providers.value.some(p=>!keys.value[p]?.trim()))return
 stop();error.value='';results.value=null;running.value=true
 worker=new Worker(new URL('./validator-worker.js',import.meta.url),{type:'module'})
 worker.onmessage=event=>{if(event.data.progress)return;stop();if(event.data.error){error.value=event.data.error;needsAttention.value=true}else{results.value=event.data.results?.[0]?.adapter || [];const resultNode=graph.value.steps.find(s=>s.kind==='result');const result=results.value.find(item=>item.id===resultNode?.id);if(result){emit('finished',{status:result.status,...(result.value!=null?{value:result.value}:{})});if(props.automatic)emit('close')}else{error.value='The validator returned no final result.';needsAttention.value=true}}}
 worker.onerror=()=>{stop();error.value='The validator could not start. Try again.';needsAttention.value=true}
 timer=setTimeout(()=>{stop();error.value='The validator timed out. Check the configured services or simplify the graph.';needsAttention.value=true},external.value.length ? Math.min(300000,30000+external.value.length*61000) : 30000)
 worker.postMessage({definition:JSON.parse(JSON.stringify(graph.value)),evaluation:{examples:[{example_id:1,input:props.input,output:props.output,reference:''}]},credentials:{...keys.value}})
}
onMounted(async()=>{try{const data=await props.api(`/projects/${props.projectId}/validator`);if(!disposed){graph.value=toGraph(data.definition);if(props.automatic){if(problem.value || external.value.length)needsAttention.value=true;else run()}}}catch(e){if(!disposed){error.value=e.message;needsAttention.value=true}}finally{if(!disposed)loading.value=false}})
onBeforeUnmount(()=>{disposed=true;stop();keys.value={}})
</script>
<template>
<StandardDialog v-if="!automatic || needsAttention" class="chat-validator-dialog" title="Validate response" eyebrow="Project validator" @close="emit('close')">
 <div class="chat-validation">
  <p class="chat-validation__intro">Check this response against your saved project validator. The preceding message is used as the input.</p>
  <details class="chat-validation__preview"><summary><span>Response being checked</span><ChevronDownIcon/></summary><p>{{ output }}</p></details>
  <p class="chat-validation__hint">Chat has no reference answer, so reference inputs are empty. Results are available only in this dialog.</p>
  <div v-if="loading" role="status" class="chat-validation__loading"><span class="chat-validation__spinner"/> Loading your validator…</div>
  <template v-else-if="graph">
   <div v-if="problem" class="chat-validation__warning"><ExclamationTriangleIcon/><div><strong>Validator needs attention</strong><p>{{ problem }}</p><RouterLink :to="`/projects/${projectId}/validator`" @click="emit('close')">Open validator editor →</RouterLink></div></div>
   <template v-else>
    <div class="chat-validation__graph"><div class="chat-validation__graph-icon"><CheckCircleIcon/></div><div><strong>Project validator</strong><span>{{ checkCount }} {{ checkCount === 1 ? 'node' : 'nodes' }} · Saved graph</span></div><span class="chat-validation__ready">Ready</span></div>
    <div v-if="external.length" class="chat-validation__warning"><ExclamationTriangleIcon/><div><strong>External services</strong><p>This graph can send the message and response to its configured services from your browser.</p><label><input v-model="externalApproved" type="checkbox"/> Allow these requests for this check</label></div></div>
    <label v-for="provider in providers" :key="provider" class="label mt-3">{{ inferencePresets[provider].label }} API key<input v-model="keys[provider]" class="field" type="password" autocomplete="off" placeholder="Enter API key"/><span class="chat-validation__hint">Held in this browser for this check.</span></label>
    <div v-if="running" class="chat-validation__loading" role="status"><span class="chat-validation__spinner"/> Running your validator…</div>
    <div v-if="results" class="chat-validation__results" aria-live="polite"><div v-if="finalResult" class="chat-validation__summary" :class="`chat-validation__status--${finalResult.status}`"><component :is="iconFor(finalResult.status)"/><div><strong>{{ statusFor(finalResult.status) }}<span v-if="finalResult.value!=null"> · {{ finalResult.value }}</span></strong><p v-if="finalResult.message">{{ finalResult.message }}</p></div></div><div class="chat-validation__results-heading">NODE RESULTS</div><div v-for="item in results.filter(r=>r.id!==finalResult?.id)" :key="item.id" class="chat-validation__row"><div class="chat-validation__row-main"><component :is="iconFor(item.status)" :class="`chat-validation__status--${item.status}`"/><div><strong>{{ nameFor(item.id) }}</strong><p v-if="item.message">{{ item.message }}</p></div></div><span :class="`chat-validation__status--${item.status}`">{{ statusFor(item.status) }}<template v-if="item.value!=null"> · {{ item.value }}</template></span></div></div>
   </template>
  </template>
  <p v-if="error" class="chat-validation__error" role="alert">{{ error }}</p>
 </div>
 <template #actions><button type="button" class="btn-secondary" @click="emit('close')">Close</button><button v-if="graph && !problem" type="button" class="btn-primary" :disabled="running || (external.length && !externalApproved) || providers.some(p=>!keys[p]?.trim())" @click="run">{{ running ? 'Running…' : results ? 'Run again' : 'Run validator' }}</button></template>
</StandardDialog>
</template>
