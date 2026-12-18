<script setup>
import {computed,defineAsyncComponent,onMounted,onBeforeUnmount,ref,watch} from 'vue'
import UiAccordion from './ui/UiAccordion.vue'
import UiTabBar from './ui/UiTabBar.vue'
import HelpPopover from './ui/HelpPopover.vue'
import ValidatorWorkbench from './ValidatorWorkbench.vue'
const FormattedValue=defineAsyncComponent(()=>import('./FormattedValue.vue'))
const props=defineProps({task:{type:Object,required:true},result:{type:Object,required:true},projectId:[String,Number],api:Function,confirmRemoval:Function})
const tab=ref('review'),validatorOpened=ref(false),workbench=ref(null)
watch(tab,value=>{if(value==='validator')validatorOpened.value=true})
const tabs=[{id:'review',label:'Responses'},{id:'validator',label:'Validator'},{id:'details',label:'Evaluation details'}]
const page=ref(1),index=ref(0),search=ref(''),debounced=ref(''),data=ref(null),loading=ref(false),error=ref(''),showReference=ref(false)
let serial=0,timer,landing='first'
const payload=computed(()=>{try{return JSON.parse(props.task.payload || '{}')}catch{return {}}})
const examples=computed(()=>data.value?.examples || [])
const current=computed(()=>examples.value[index.value])
const hasBase=computed(()=>!!props.result.base_aggregate)
const totalPages=computed(()=>Math.max(1,Math.ceil((data.value?.total || 0)/10)))
const evaluationPage=computed(()=>({...props.result,examples:examples.value}))
const pendingSearch=computed(()=>search.value!==debounced.value)
const validatorState=computed(()=>workbench.value ? {running:workbench.value.running,canRun:workbench.value.canRun,hasResults:workbench.value.hasResults} : null)
function runValidator(){workbench.value?.run()}
function stopValidator(){workbench.value?.stop()}
defineExpose({tab,validatorState,runValidator,stopValidator})
async function load(){
 const request=++serial;loading.value=true;error.value=''
 try{
  const q=new URLSearchParams({page:String(page.value),page_size:'10'});if(debounced.value)q.set('search',debounced.value)
  const response=await props.api(`/projects/${props.projectId}/tasks/${props.task.id}/examples?${q}`);if(request!==serial)return
  const lastPage=Math.max(1,Math.ceil(response.total/10));if(page.value>lastPage){page.value=lastPage;return}
  data.value=response;index.value=landing==='last' ? Math.max(0,response.examples.length-1) : landing==='preserve' ? Math.min(index.value,Math.max(0,response.examples.length-1)) : 0;landing='first'
 }catch(e){if(request===serial)error.value=e.message}finally{if(request===serial)loading.value=false}
}
function previous(){if(loading.value || pendingSearch.value)return;if(index.value>0){index.value--}else if(page.value>1){landing='last';page.value--}}
function next(){if(loading.value || pendingSearch.value)return;if(index.value<examples.value.length-1){index.value++}else if(page.value<totalPages.value){landing='first';page.value++}}

watch(search,value=>{clearTimeout(timer);timer=setTimeout(()=>{debounced.value=value},250)})
watch(debounced,()=>{landing='first';if(page.value!==1)page.value=1;else load()})
watch(page,load)
onMounted(load)
onBeforeUnmount(()=>{serial++;clearTimeout(timer)})
</script>
<template>
<div class="comparison-review">
 <div class="comparison-review__heading"><div><p class="eyebrow">EVALUATION</p><h3>{{ hasBase ? 'Compare answers' : 'Model answers' }}</h3></div><span class="comparison-review__count">{{ data?.sample_total ?? result.aggregate?.examples ?? '—' }} examples</span></div>
 <UiTabBar v-model="tab" :tabs="tabs" prefix="evaluation-review" label="Evaluation sections"/>
 <div v-show="tab==='details'" id="evaluation-review-panel-details" role="tabpanel" aria-labelledby="evaluation-review-tab-details" class="dialog-tab-panel">
 <dl class="comparison-review__facts"><div><dt>Starting model</dt><dd>{{ task.model || payload.model || 'Not recorded' }}</dd></div><div><dt>Model revision</dt><dd>{{ payload.revision || 'Not recorded' }}</dd></div><div><dt>Adapter</dt><dd>{{ task.adapter_attempt_id ? (task.adapter_name || `Attempt #${task.adapter_attempt_id}`) : 'None' }}<span v-if="task.adapter_available===false"> · removed</span></dd></div><div><dt>Dataset</dt><dd>{{ task.dataset_name || (payload.version_id ? `Dataset #${payload.version_id}` : 'Not recorded') }} · {{ result.split || 'split not recorded' }}</dd></div></dl>
 <UiAccordion title="Prompt and generation settings" description="Inspect what both models were given"><div class="comparison-review__settings"><strong>System prompt</strong><pre>{{ payload.system_prompt || 'No system prompt recorded.' }}</pre><strong>Generation settings</strong><p v-if="result.generation_settings">{{ result.generation_settings.do_sample === false ? 'Deterministic decoding' : 'Sampling' }} · maximum {{ result.generation_settings.max_new_tokens }} new tokens</p><p v-else>Not recorded for this evaluation.</p></div></UiAccordion>
 <p class="text-xs text-[#aaa3b3]">Validation data <HelpPopover label="About validation data">Repeatedly choosing a model using the same validation examples can overfit the evaluation process. Keep a separate held-out test set independent of training and checkpoint selection.</HelpPopover></p>
 </div>
 <div v-show="tab==='review'" id="evaluation-review-panel-review" role="tabpanel" aria-labelledby="evaluation-review-tab-review" class="dialog-tab-panel">

 <div class="comparison-review__filters"><label class="label">Search examples<input v-model="search" class="field" placeholder="Search input or responses"/></label></div>
 <p v-if="error" role="alert" class="text-sm text-red-300">{{ error }} <button type="button" class="underline" @click="load">Retry</button></p><p v-if="loading" role="status" class="text-xs text-[#aaa3b3]">Loading examples…</p>
 <template v-if="current && !loading"><div class="comparison-review__navigation"><button type="button" class="btn-secondary" :disabled="pendingSearch || (page===1 && index===0)" @click="previous">Previous</button><span>Example {{ (page-1)*10+index+1 }} of {{ data.total }}<span v-if="debounced"> matching</span> · #{{ current.example_id }}</span><button type="button" class="btn-secondary" :disabled="pendingSearch || (page===totalPages && index===examples.length-1)" @click="next">Next</button></div>
  <div class="training-comparison__value"><div class="training-comparison__value-header">Input</div><div class="training-comparison__value-body"><FormattedValue :value="current.input ?? ''"/></div></div>
  <label class="comparison-review__reference"><input v-model="showReference" type="checkbox"/> Show reference answer</label><div v-if="showReference" class="training-comparison__value training-comparison__value--reference"><div class="training-comparison__value-header">Reference</div><div class="training-comparison__value-body"><FormattedValue :value="current.reference ?? ''"/></div></div>
  <div class="training-comparison__outputs"><div v-if="hasBase" class="training-comparison__value training-comparison__value--base"><div class="training-comparison__value-header"><span>Starting model</span><span v-if="current.base?.generation_limit_reached">Generation limit reached</span></div><div class="training-comparison__value-body"><FormattedValue :value="current.base?.output ?? 'Output not recorded'"/></div></div><div class="training-comparison__value training-comparison__value--adapter"><div class="training-comparison__value-header"><span>{{ hasBase ? 'Adapter' : 'Model output' }}</span><span v-if="current.generation_limit_reached">Generation limit reached</span></div><div class="training-comparison__value-body"><FormattedValue :value="current.output ?? 'Output not recorded'"/></div></div></div>
  <div class="comparison-review__navigation comparison-review__navigation--bottom"><button type="button" class="btn-secondary" :disabled="pendingSearch || (page===1 && index===0)" @click="previous">Previous</button><span>{{ (page-1)*10+index+1 }} / {{ data.total }}</span><button type="button" class="btn-primary" :disabled="pendingSearch || (page===totalPages && index===examples.length-1)" @click="next">Next example</button></div>
 </template><p v-else-if="!loading && data && !data.total" class="text-sm text-[#aaa3b3]">No examples match your search.</p>
 </div>
 <div v-show="tab==='validator'" id="evaluation-review-panel-validator" role="tabpanel" aria-labelledby="evaluation-review-tab-validator" class="dialog-tab-panel">
 <div class="comparison-review__navigation"><button type="button" class="btn-secondary" :disabled="loading || pendingSearch || page<=1" @click="page--">Previous page</button><span>Page {{ page }} of {{ totalPages }} · {{ data?.total ?? 0 }} examples</span><button type="button" class="btn-secondary" :disabled="loading || pendingSearch || page>=totalPages" @click="page++">Next page</button></div>
 <p class="text-xs leading-relaxed text-[#aaa3b3]">Results cover this page of examples. Filters apply to {{ hasBase ? 'adapter' : 'model' }} results.</p>
 <p v-if="!examples.length" class="text-xs text-[#aaa3b3]">No examples are loaded for these filters.</p>
 <ValidatorWorkbench v-if="examples.length && validatorOpened" ref="workbench" :key="`${task.id}-${page}-${debounced}`" :project-id="projectId" :task-id="task.id" :result-hash="task.result_hash" :evaluation="evaluationPage" :api="api" :confirm-removal="confirmRemoval"/>
 </div>
</div>
</template>
