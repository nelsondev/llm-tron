<script setup>
import { computed, ref, watch, onMounted, onBeforeUnmount, defineAsyncComponent } from 'vue'
import StandardDialog from './StandardDialog.vue'
import WorkspaceCard from './ui/WorkspaceCard.vue'
import UiBadge from './ui/UiBadge.vue'
import UiButton from './ui/UiButton.vue'
import CardHeading from './ui/CardHeading.vue'
import PopoverMenu from './PopoverMenu.vue'
import MenuItem from './ui/MenuItem.vue'
import { EyeIcon, TrashIcon, PlayIcon } from '@heroicons/vue/24/outline'
const LossHistoryChart=defineAsyncComponent(()=>import('./LossHistoryChart.vue'))
const props=defineProps({projectId:[String,Number], api:Function, refreshKey:Number, canTrain:Boolean, confirmRemoval:Function, view:{type:String,default:'grid'}})
const emit=defineEmits(['view-run','error','count','changed'])
const studies=ref([]), busy=ref(null), selectedId=ref(null)
const selected=computed(()=>studies.value.find(g=>g.study.id===selectedId.value))
const ranked=computed(()=>(selected.value?.trials||[]).filter(t=>t.status==='completed' && Number.isFinite(t.validation_loss)).slice().sort((a,b)=>a.validation_loss-b.validation_loss))
const best=g=>g.trials.filter(t=>t.status==='completed' && Number.isFinite(t.validation_loss)).sort((a,b)=>a.validation_loss-b.validation_loss)[0]
const number=v=>typeof v==='number'&&!Number.isInteger(v)?Number(v.toPrecision(4)).toString():String(v)
const label=k=>({steps:'Steps',learning_rate:'Learning rate',lora_rank:'LoRA rank',lora_dropout:'Dropout',weight_decay:'Weight decay'}[k]||k.replaceAll('_',' '))
const active=t=>['queued','preparing','running','cancelling'].includes(t.status)
let timer, generation=0
async function load(){ const id=props.projectId, token=++generation; if(!id){studies.value=[];emit('count',0);return} try { const data=await props.api(`/projects/${id}/optimizations`); if(token===generation) { studies.value=data.studies; emit('count',data.studies.length) } } catch(e){ if(token===generation) emit('error',e.message) } }
async function action(group,what){ busy.value=group.study.id;try {await props.api(`/projects/${props.projectId}/optimizations/${group.study.id}/${what}`,{method:'POST',body:'{}'});await load()}catch(e){emit('error',e.message)}finally{busy.value=null} }
async function remove(group){ if(!await props.confirmRemoval(group.study.name,'This study and its generated runs will be removed from the training list. Their saved data and artifacts are retained.')) return; busy.value=group.study.id;try {await props.api(`/projects/${props.projectId}/optimizations/${group.study.id}`,{method:'DELETE'});selectedId.value=null;await load();emit('changed')}catch(e){emit('error',e.message)}finally{busy.value=null} }
function openRun(id){selectedId.value=null;emit('view-run',id)}
watch(()=>props.projectId,()=>{selectedId.value=null;load()})
watch(()=>props.refreshKey,()=>load())
onMounted(()=>{load();timer=setInterval(load,15000)})
onBeforeUnmount(()=>{generation++;clearInterval(timer)})
</script>
<template>
  <div v-if="studies.length" class="mb-3" :class="view==='grid' ? 'grid gap-3 md:grid-cols-2 xl:grid-cols-3' : 'space-y-3'">
    <WorkspaceCard v-for="g in studies" :key="g.study.id" class="clickable-card" :class="view==='grid' ? 'workspace-card--grid' : ''" role="button" tabindex="0" :aria-label="`View optimization ${g.study.name}`" @click="!$event.target.closest('button, a') && (selectedId=g.study.id)" @keydown.enter.self.prevent="selectedId=g.study.id" @keydown.space.self.prevent="selectedId=g.study.id">
      <div class="workspace-card__body"><CardHeading><h3 class="break-words text-[15px] font-bold">{{ g.study.name }}</h3><UiBadge class="bg-[#2c2934] text-[#a7a2b2]">{{ g.study.state }}</UiBadge></CardHeading><p class="mt-2 text-xs text-[#a39cab]">Optuna study · validation loss</p>
        <div class="card-metrics mt-4"><div><span>Trials</span><strong>{{ g.trials.length }} / {{ g.study.trial_limit }}</strong></div><div><span>Best loss</span><strong>{{ best(g)?.validation_loss?.toFixed(4) ?? '—' }}</strong></div><div><span>Pruned</span><strong>{{ g.trials.filter(t=>t.display_status==='pruned').length }}</strong></div></div>
        <div class="mt-3 h-1.5 overflow-hidden rounded-full bg-[#393543]"><div class="h-full rounded-full bg-[#74b9e5]" :style="{width:`${100*g.trials.filter(t=>!active(t)).length/g.study.trial_limit}%`}"></div></div>
        <p class="mt-3 text-xs text-[#aaa3b3]">{{ g.trials.find(active) ? `Trial ${g.trials.find(active).number} · ${g.trials.find(active).display_status}` : g.study.state==='draft' ? 'Ready to start' : `${g.trials.filter(t=>t.status==='completed').length} completed` }}</p>
      </div><div class="workspace-card__actions"><span class="mr-auto text-xs text-[#9992a0]">Validation loss · lower is better</span><button v-if="g.study.state==='draft' && canTrain" type="button" class="icon-control text-[#9ed8b4] disabled:cursor-not-allowed disabled:opacity-50" :disabled="!!busy" :aria-label="`Start ${g.study.name}`" :title="`Start ${g.study.name}`" @click.stop="action(g,'start')"><PlayIcon class="h-4 w-4"/></button><PopoverMenu :label="`Actions for ${g.study.name}`"><template #default="{close}"><MenuItem @click="close();selectedId=g.study.id"><EyeIcon class="h-4 w-4"/> View study</MenuItem><MenuItem class="text-red-300" :disabled="!!busy || g.study.state==='running' || g.trials.some(active)" @click="close();remove(g)"><TrashIcon class="h-4 w-4"/> Remove study</MenuItem></template></PopoverMenu></div>
    </WorkspaceCard>
  </div>
  <StandardDialog v-if="selected" :title="selected.study.name" eyebrow="OPTUNA STUDY" wide @close="selectedId=null">
    <div class="space-y-5"><div class="flex flex-wrap items-center justify-between gap-3"><div><p class="text-sm font-semibold">Automatic hyperparameter search</p><p class="mt-1 text-xs leading-relaxed text-[#aaa3b3]">Trials run sequentially. Optuna uses validation loss to choose later settings.<span v-if="selected.study.time_limit_seconds"> Time budget: {{ (selected.study.time_limit_seconds/3600).toFixed(2).replace(/\.?0+$/, '') }} h; a running trial may finish after the limit.</span><span v-if="selected.study.completion_reason==='time_budget'"> Stopped scheduling at the time limit.</span></p></div><UiBadge>{{ selected.study.state }}</UiBadge></div>
      <div class="grid grid-cols-2 gap-3 sm:grid-cols-4"><div class="rounded-xl border border-line bg-[#1d1a24] p-3"><p class="text-xs text-[#aaa3b3]">Trials</p><p class="mt-1 text-lg font-bold">{{ selected.trials.length }} / {{ selected.study.trial_limit }}</p></div><div class="rounded-xl border border-line bg-[#1d1a24] p-3"><p class="text-xs text-[#aaa3b3]">Best loss</p><p class="mt-1 text-lg font-bold text-[#8fd9b2]">{{ ranked[0]?.validation_loss?.toFixed(4) ?? '—' }}</p></div><div class="rounded-xl border border-line bg-[#1d1a24] p-3"><p class="text-xs text-[#aaa3b3]">Completed</p><p class="mt-1 text-lg font-bold">{{ ranked.length }}</p></div><div class="rounded-xl border border-line bg-[#1d1a24] p-3"><p class="text-xs text-[#aaa3b3]">Pruned</p><p class="mt-1 text-lg font-bold">{{ selected.trials.filter(t=>t.display_status==='pruned').length }}</p></div></div>
      <LossHistoryChart :runs="selected.trials"/>
      <section><h3 class="text-sm font-semibold">Search ranges</h3><div class="mt-2 flex flex-wrap gap-2"><span v-for="(range,key) in selected.study.search_space" :key="key" class="rounded-lg border border-line bg-[#1d1a24] px-3 py-2 text-xs"><span class="text-[#aaa3b3]">{{ label(key) }}</span> <strong class="ml-1">{{ number(range[0]) }} – {{ number(range[1]) }}</strong></span></div><p class="mt-3 text-xs leading-relaxed text-[#aaa3b3]">After three completed trials, Optuna may stop a trial at a validation checkpoint at or after step 60 if its best result is worse than the median at the same step. Pruned and failed trials count toward the limit.</p></section>
      <section><div class="flex items-center justify-between gap-3"><h3 class="text-sm font-semibold">Trials</h3><span class="text-xs text-[#aaa3b3]">Newest first</span></div><div v-if="selected.trials.length" class="mt-2 overflow-hidden rounded-xl border border-line"><button v-for="t in [...selected.trials].reverse()" :key="t.id" type="button" class="block w-full border-b border-line p-3 text-left transition hover:bg-[#282530] focus-visible:relative focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400 last:border-0" :aria-label="`View trial ${t.number}`" @click="openRun(t.id)"><div class="flex flex-wrap items-center justify-between gap-2"><span class="text-sm font-semibold text-violet-200">Trial {{ t.number }} <span v-if="ranked[0]?.id===t.id" class="ml-1 text-xs text-[#8fd9b2]">Best</span></span><div class="flex items-center gap-3"><span v-if="t.validation_loss != null" class="text-sm font-semibold">{{ t.validation_loss.toFixed(4) }}</span><UiBadge>{{ t.display_status || t.status }}</UiBadge></div></div><p class="mt-2 break-words text-xs leading-relaxed text-[#aaa3b3]">{{ Object.entries(t.params).map(([k,v])=>`${label(k)}: ${number(v)}`).join(' · ') }}<span v-if="t.pruned_at_step"> · stopped at step {{ t.pruned_at_step }}</span></p></button></div><p v-else class="mt-2 rounded-xl border border-dashed border-line p-5 text-center text-xs text-[#aaa3b3]">No trials yet. Start the study when you’re ready.</p></section>
    </div>
    <template #actions><UiButton variant="secondary" @click="selectedId=null">Close</UiButton><UiButton v-if="selected.study.state==='draft'" variant="primary" :disabled="!!busy || !canTrain" @click="action(selected,'start')">Start study</UiButton><UiButton v-if="['draft','running'].includes(selected.study.state)" variant="secondary" :disabled="!!busy" @click="action(selected,'cancel')">Cancel study</UiButton><UiButton v-if="selected.study.state!=='running' && !selected.trials.some(active)" variant="secondary" class="text-red-300" :disabled="!!busy" @click="remove(selected)">Remove study</UiButton></template>
  </StandardDialog>
</template>
