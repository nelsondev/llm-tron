<script setup>
import { computed, ref, watch, onMounted, onBeforeUnmount, defineAsyncComponent } from 'vue'
import StandardDialog from './StandardDialog.vue'
import UiTabBar from './ui/UiTabBar.vue'
import PaginationControls from './ui/PaginationControls.vue'
import WorkspaceCard from './ui/WorkspaceCard.vue'
import UiBadge from './ui/UiBadge.vue'
import UiButton from './ui/UiButton.vue'
import HelpPopover from './ui/HelpPopover.vue'
import CardHeading from './ui/CardHeading.vue'
import { EyeIcon, TrashIcon, PlayIcon, PauseIcon, StopIcon } from '@heroicons/vue/24/outline'
const LossHistoryChart=defineAsyncComponent(()=>import('./LossHistoryChart.vue'))
const props=defineProps({projectId:[String,Number], api:Function, refreshKey:Number, canTrain:Boolean, confirmRemoval:Function, view:{type:String,default:'grid'}})
const emit=defineEmits(['view-run','use-best','error','count','changed'])
const studies=ref([]), busy=ref(null), selectedId=ref(null), selected=ref(null), page=ref(1), total=ref(0)
const pageSize=computed(()=>props.view==='grid'?9:20)
const ranked=computed(()=>(selected.value?.trials||[]).filter(t=>t.status==='completed' && Number.isFinite(t.validation_loss)).slice().sort((a,b)=>a.validation_loss-b.validation_loss))
const bestAdapter=g=>g.trials.filter(t=>t.status==='completed' && t.adapter_available && Number.isFinite(t.validation_loss)).slice().sort((a,b)=>a.validation_loss-b.validation_loss)[0]
const removableWeights=g=>{const keep=bestAdapter(g);return keep ? g.trials.filter(t=>t.id!==keep.id && t.has_weights && !active(t) && Number.isFinite(t.validation_loss)) : []}
const date=value=>value ? new Date(value.replace(' ','T')+'Z').toLocaleDateString(undefined,{month:'short',day:'numeric',year:'numeric'}) : '—'
const number=v=>typeof v==='number'&&!Number.isInteger(v)?Number(v.toPrecision(4)).toString():String(v)
const label=k=>({steps:'Steps',learning_rate:'Learning rate',lora_rank:'LoRA rank',lora_dropout:'Dropout',weight_decay:'Weight decay',l1_regularization:'L1 penalty',l2_regularization:'L2 penalty'}[k]||k.replaceAll('_',' '))
const active=t=>['queued','preparing','running','cancelling'].includes(t.status)
const studyTab=ref('results')
const studyTabs=[{id:'results',label:'Results'},{id:'trials',label:'Trials'},{id:'setup',label:'Search setup'}]
const studyState=g=>{const trial=g.summary?.active || g.trials?.find(active);return g.study.state==='paused' && trial && ['preparing','running'].includes(trial.display_status || trial.status) && trial.pause_requested && !trial.pause_acknowledged ? 'pausing' : g.study.state}
let timer, refreshTimer, generation=0, detailGeneration=0, lastLoad=0, listInFlight=false, listPending=false, livePending=false, detailInFlight=false, detailPending=false
async function loadSelected(){
  if(detailInFlight){detailPending=true;return}
  const id=selectedId.value, project=props.projectId, token=++detailGeneration;if(!id)return
  detailInFlight=true
  try{const data=await props.api(`/projects/${project}/optimizations/${id}`);if(token===detailGeneration && selectedId.value===id && String(props.projectId)===String(project))selected.value=data}
  catch(e){if(token===detailGeneration && selectedId.value===id){selectedId.value=null;selected.value=null;emit('error',e.message)}}
  finally{detailInFlight=false;if(detailPending){detailPending=false;if(selectedId.value)void loadSelected()}}
}
async function load(){
  const token=++generation
  if(listInFlight){listPending=true;return}
  const id=props.projectId, currentPage=page.value
  if(!id){studies.value=[];total.value=0;emit('count',0);return}
  listInFlight=true
  try { const data=await props.api(`/projects/${id}/optimizations?page=${currentPage}&page_size=${pageSize.value}&summary=1`); if(token===generation && String(props.projectId)===String(id)) { if(data.total>0 && (currentPage-1)*pageSize.value>=data.total){page.value=Math.ceil(data.total/pageSize.value);return} studies.value=data.studies;total.value=data.total;emit('count',data.total);lastLoad=Date.now();if(selectedId.value)void loadSelected() } }
  catch(e){if(token===generation)emit('error',e.message)}
  finally {listInFlight=false;if(listPending){listPending=false;livePending=false;void load()}else if(livePending){livePending=false;scheduleLoad()}}
}
function scheduleLoad(){if(listInFlight){livePending=true;return}if(refreshTimer)return;refreshTimer=setTimeout(()=>{refreshTimer=null;load()},Math.max(0,5000-(Date.now()-lastLoad)))}
function openStudy(id){studyTab.value='results';detailGeneration++;selected.value=null;selectedId.value=id;void loadSelected()}
function closeStudy(){selectedId.value=null;selected.value=null;detailGeneration++}
async function action(group,what){ busy.value=group.study.id;try {await props.api(`/projects/${props.projectId}/optimizations/${group.study.id}/${what}`,{method:'POST',body:'{}'});await load()}catch(e){emit('error',e.message)}finally{busy.value=null} }
async function remove(group){ if(!await props.confirmRemoval(group.study.name,'This permanently deletes the study, its trials, their logs and artifacts, and associated evaluations. The worker removes its local files when it next connects.')) return; busy.value=group.study.id;try {await props.api(`/projects/${props.projectId}/optimizations/${group.study.id}`,{method:'DELETE'});closeStudy();await load();emit('changed')}catch(e){emit('error',e.message)}finally{busy.value=null} }
async function pruneAdapters(group){ const keep=bestAdapter(group), candidates=removableWeights(group); if(!keep || !candidates.length)return; if(!await props.confirmRemoval(group.study.name,`Permanently remove adapter and checkpoint weights from ${candidates.length} scored trials? Trial ${keep.number}, trial history, and completed evaluations will be kept.`))return; busy.value=group.study.id; try { await props.api(`/projects/${props.projectId}/optimizations/${group.study.id}/prune-adapters`,{method:'POST',body:'{}'}); await load(); emit('changed') } catch(e){emit('error',e.message)} finally{busy.value=null} }
function studyContextItems(group){const state=group.study.state,items=[{id:'view',label:'View study',icon:EyeIcon}];if(state==='draft' && props.canTrain)items.push({id:'start',label:'Start study',icon:PlayIcon,disabled:!!busy.value});if(['running','paused'].includes(state))items.push({id:state==='paused'?'resume':'pause',label:state==='paused'?'Resume study':'Pause study',icon:state==='paused'?PlayIcon:PauseIcon,disabled:!!busy.value});if(['draft','running','paused'].includes(state))items.push({id:'cancel',label:'Cancel study',icon:StopIcon,disabled:!!busy.value});if(!['running','paused'].includes(state) && !group.summary.active)items.push({id:'remove',label:'Remove study',icon:TrashIcon,danger:true,disabled:!!busy.value});return items}
function applyStudyAction(group,name){if(name==='view')openStudy(group.study.id);else if(name==='remove')remove(group);else action(group,name)}
function openRun(id){closeStudy();emit('view-run',id)}
function useBest(mode){if(!selected.value || !ranked.value.length)return;const request={trial:ranked.value[0],study:selected.value.study,mode};closeStudy();emit('use-best',request)}
watch(()=>props.projectId,()=>{closeStudy();if(page.value!==1)page.value=1;else load()})
watch(()=>props.view,()=>{if(page.value!==1)page.value=1;else load()})
watch(page,()=>load())
watch(()=>props.refreshKey,scheduleLoad)
onMounted(()=>{load();timer=setInterval(scheduleLoad,15000)})
onBeforeUnmount(()=>{generation++;detailGeneration++;clearInterval(timer);clearTimeout(refreshTimer)})
</script>
<template>
  <div v-if="studies.length" class="mb-3" :class="view==='grid' ? 'grid gap-3 md:grid-cols-2 xl:grid-cols-3' : 'space-y-3'">
    <WorkspaceCard v-for="g in studies" :key="g.study.id" class="clickable-card" :class="view==='grid' ? 'workspace-card--grid' : ''" role="button" tabindex="0" :aria-label="`View optimization ${g.study.name}`" :context-title="g.study.name" :context-items="studyContextItems(g)" @context-action="applyStudyAction(g,$event)" @click="!$event.target.closest('button, a') && openStudy(g.study.id)" @keydown.enter.self.prevent="openStudy(g.study.id)" @keydown.space.self.prevent="openStudy(g.study.id)">
      <template #header><CardHeading><h3 class="break-words text-[15px] font-bold">{{ g.study.name }}</h3><UiBadge class="bg-[#2c2934] text-[#a7a2b2]">{{ studyState(g) }}</UiBadge></CardHeading><p class="mt-2 text-xs text-[#a39cab]">{{ g.study.sampler === 'gaussian' ? 'Gaussian process' : 'TPE' }}</p>
        </template><div class="card-metrics mt-4"><div><span>Trials</span><strong>{{ g.summary.total }} / {{ g.study.trial_limit }}</strong></div><div><span>Best loss</span><strong>{{ g.summary.best_loss?.toFixed(4) ?? '—' }}</strong></div><div><span>Pruned</span><strong>{{ g.summary.pruned }}</strong></div></div>
        <div class="mt-3 h-1.5 overflow-hidden rounded-full bg-[#393543]"><div class="h-full rounded-full bg-[#74b9e5]" :style="{width:`${100*g.summary.finished/g.study.trial_limit}%`}"></div></div>
        <p class="mt-3 text-xs text-[#aaa3b3]">{{ g.summary.active ? `Trial ${g.summary.active.number} · ${g.summary.active.display_status}` : g.study.state==='draft' ? 'Ready to start' : `${g.summary.completed} completed` }} · {{ date(g.study.created_at) }}</p>
    </WorkspaceCard>
  </div>
  <PaginationControls v-if="total>pageSize" v-model="page" :total="total" :page-size="pageSize" label="studies"/>
  <StandardDialog v-if="selectedId" :title="selected?.study.name || 'Loading study…'" eyebrow="OPTUNA STUDY" wide @close="closeStudy">
    <div v-if="!selected" role="status" class="space-y-3"><div v-for="i in 3" :key="i" class="skeleton h-10"></div></div><div v-else class="space-y-5"><div class="flex flex-wrap items-center justify-between gap-3"><div><p class="text-sm font-semibold">Automatic hyperparameter search</p><p class="mt-1 text-xs text-[#aaa3b3]">{{ selected.study.sampler === 'gaussian' ? 'Gaussian process' : 'TPE' }} · {{ Math.round((selected.study.exploration_rate || 0)*100) }}% exploration <HelpPopover label="About this study">Trials run sequentially. The sampler uses validation loss to choose later settings.<template v-if="selected.study.time_limit_seconds"> Time budget: {{ (selected.study.time_limit_seconds/3600).toFixed(2).replace(/\.?0+$/, '') }} hours; an active trial may finish after the limit.</template></HelpPopover></p><p v-if="selected.study.completion_reason==='sampler_failed'" class="mt-1 text-xs text-red-300">The sampler failed. Check server logs before starting a new study.</p><p v-else-if="selected.study.completion_reason==='time_budget'" class="mt-1 text-xs text-[#aaa3b3]">Stopped at the time limit.</p></div><div class="flex items-center gap-2"><UiBadge>{{ studyState(selected) }}</UiBadge><HelpPopover label="About pausing">Pausing holds the active training process and its GPU memory. The study clock pauses too. Restarting the worker interrupts the trial; checkpoints do not support exact resume.</HelpPopover></div></div>
      <UiTabBar v-model="studyTab" :tabs="studyTabs" prefix="study-detail" label="Study sections"/>
      <div v-show="studyTab==='results'" id="study-detail-panel-results" role="tabpanel" aria-labelledby="study-detail-tab-results" class="dialog-tab-panel">
      <div class="grid grid-cols-2 gap-3 sm:grid-cols-4"><div class="rounded-xl border border-line bg-[#1d1a24] p-3"><p class="text-xs text-[#aaa3b3]">Trials</p><p class="mt-1 text-lg font-bold">{{ selected.trials.length }} / {{ selected.study.trial_limit }}</p></div><div class="rounded-xl border border-line bg-[#1d1a24] p-3"><p class="text-xs text-[#aaa3b3]">Best loss</p><p class="mt-1 text-lg font-bold text-[#8fd9b2]">{{ ranked[0]?.validation_loss?.toFixed(4) ?? '—' }}</p></div><div class="rounded-xl border border-line bg-[#1d1a24] p-3"><p class="text-xs text-[#aaa3b3]">Completed</p><p class="mt-1 text-lg font-bold">{{ ranked.length }}</p></div><div class="rounded-xl border border-line bg-[#1d1a24] p-3"><p class="text-xs text-[#aaa3b3]">Pruned</p><p class="mt-1 text-lg font-bold">{{ selected.trials.filter(t=>t.display_status==='pruned').length }}</p></div></div>
      <LossHistoryChart :runs="selected.trials" :project-id="projectId" :study="selected.study" :api="api"/><div v-if="removableWeights(selected).length" class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-[#171820] p-3"><p class="text-xs leading-relaxed text-[#aaa3b3]">Remove weights from {{ removableWeights(selected).length }} other scored trials. Results and evaluations remain.</p><button type="button" class="btn-secondary text-xs" :disabled="!!busy" @click="pruneAdapters(selected)">Keep best adapter</button></div>
      </div>
      <div v-show="studyTab==='setup'" id="study-detail-panel-setup" role="tabpanel" aria-labelledby="study-detail-tab-setup" class="dialog-tab-panel">
      <section><h3 class="text-sm font-semibold">Search ranges</h3><div class="mt-2 flex flex-wrap gap-2"><span v-for="(range,key) in selected.study.search_space" :key="key" class="rounded-lg border border-line bg-[#1d1a24] px-3 py-2 text-xs"><span class="text-[#aaa3b3]">{{ label(key) }}</span> <strong class="ml-1">{{ number(range[0]) }} – {{ number(range[1]) }}</strong></span></div><HelpPopover label="About trial pruning">After three comparable completed trials, Optuna may stop a trial once it has reached at least 25% of its own step budget and two validation checkpoints, if its best loss is worse than the median at the same step. Pruned and failed trials count toward the trial limit.</HelpPopover></section>
      </div>
      <div v-show="studyTab==='trials'" id="study-detail-panel-trials" role="tabpanel" aria-labelledby="study-detail-tab-trials" class="dialog-tab-panel">
      <section><div class="flex items-center justify-between gap-3"><h3 class="text-sm font-semibold">Trials</h3><span class="text-xs text-[#aaa3b3]">Newest first</span></div><div v-if="selected.trials.length" class="mt-2 overflow-hidden rounded-xl border border-line"><button v-for="t in [...selected.trials].reverse()" :key="t.id" type="button" class="block w-full border-b border-line p-3 text-left transition hover:bg-[#282530] focus-visible:relative focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400 last:border-0" :aria-label="`View trial ${t.number}`" @click="openRun(t.id)"><div class="flex flex-wrap items-center justify-between gap-2"><span class="text-sm font-semibold text-violet-200">Trial {{ t.number }} <span v-if="ranked[0]?.id===t.id" class="ml-1 text-xs text-[#8fd9b2]">Best</span></span><div class="flex items-center gap-3"><span v-if="t.validation_loss != null" class="text-sm font-semibold">{{ t.validation_loss.toFixed(4) }}<span v-if="['pruned','pruning'].includes(t.display_status)" class="ml-1 text-xs font-normal text-[#d6bc8a]">last checkpoint</span></span><span v-if="t.status==='completed' && !t.adapter_available" class="text-xs text-[#aaa3b3]">Adapter unavailable</span><UiBadge>{{ t.pause_requested ? (t.pause_acknowledged ? 'paused' : 'pausing') : (t.display_status || t.status) }}</UiBadge></div></div><p class="mt-2 break-words text-xs leading-relaxed text-[#aaa3b3]">{{ Object.entries(t.params).map(([k,v])=>`${label(k)}: ${number(v)}`).join(' · ') }}<span v-if="t.pruned_at_step"> · stopped at step {{ t.pruned_at_step }}</span></p></button></div><p v-else class="mt-2 rounded-xl border border-dashed border-line p-5 text-center text-xs text-[#aaa3b3]">No trials yet. Start the study when you’re ready.</p></section>
      </div>
    </div>
    <template #actions><UiButton variant="secondary" @click="closeStudy">Close</UiButton><template v-if="selected"><UiButton v-if="ranked.length" variant="secondary" :disabled="!!busy" @click="useBest('single')">New single from best</UiButton><UiButton v-if="ranked.length" variant="primary" :disabled="!!busy" @click="useBest('auto')">New auto from best</UiButton><UiButton v-if="selected.study.state==='draft'" variant="primary" :disabled="!!busy || !canTrain" @click="action(selected,'start')">Start study</UiButton><UiButton v-if="['running','paused'].includes(selected.study.state)" variant="secondary" :disabled="!!busy" @click="action(selected,selected.study.state==='paused' ? 'resume' : 'pause')">{{ selected.study.state==='paused' ? 'Resume study' : 'Pause study' }}</UiButton><UiButton v-if="['draft','running','paused'].includes(selected.study.state)" variant="secondary" :disabled="!!busy" @click="action(selected,'cancel')">Cancel study</UiButton><UiButton v-if="!['running','paused'].includes(selected.study.state) && !selected.trials.some(active)" variant="secondary" class="text-red-300" :disabled="!!busy" @click="remove(selected)">Remove study</UiButton></template></template>
  </StandardDialog>
</template>
