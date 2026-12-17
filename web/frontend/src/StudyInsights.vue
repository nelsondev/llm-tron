<script setup>
import { computed, ref, watch } from 'vue'
import { Scatter } from 'vue-chartjs'
import { Chart as ChartJS, LinearScale, LogarithmicScale, PointElement, LineElement, Tooltip, Legend } from 'chart.js'
import UiAccordion from './ui/UiAccordion.vue'
import { parameterSpecs, formatParameter } from './loss-chart-data.js'
ChartJS.register(LinearScale, LogarithmicScale, PointElement, LineElement, Tooltip, Legend)
const props=defineProps({projectId:[String,Number], study:Object, api:Function, view:String, active:Boolean, scale:String, bounds:Object})
const emit=defineEmits(['values'])
const data=ref(null), importance=ref(null), busy=ref(false), importanceBusy=ref(false), error=ref('')
const view=computed(()=>props.view), selected=ref([]), includePruned=ref(false), anchor=ref(''), xParam=ref('learning_rate'), yParam=ref('steps')
const palette=['#80d5bc','#83bdef','#e5b67d','#bd9be8','#f096aa','#a3c875']
const specs=computed(()=>parameterSpecs.filter(p=>data.value?.trials.some(t=>Number.isFinite(t.params?.[p.key] ?? t.config?.[p.key]))))
const param=(t,k)=>t.params?.[k] ?? t.config?.[k]
const possible=computed(()=>data.value?.trials.filter(t=>t.checkpoints.length) || [])
const anchorTrial=computed(()=>possible.value.find(t=>String(t.id)===String(anchor.value)))
const eligible=computed(()=>possible.value.filter(t=>{
  if(!includePruned.value && t.status!=='completed') return false
  const ref=anchorTrial.value, a=ref && param(ref,'learning_rate'), b=param(t,'learning_rate')
  return !ref || (Number.isFinite(a) && Number.isFinite(b) && a>0 && b>=a/2 && b<=a*2)
}))
const chosen=computed(()=>eligible.value.filter(t=>selected.value.includes(t.id)).slice(0,6))
function pointColor(loss, list){const values=list.map(t=>t.best_loss).filter(Number.isFinite), min=Math.min(...values), max=Math.max(...values);const r=max===min?0.5:(loss-min)/(max-min);return `hsl(${Math.round(165-135*r)} 60% 62%)`}
const axisLabel=computed(()=>({curves:['Optimizer steps','Validation loss'],best:['Planned maximum steps','Step of best recorded checkpoint'],cost:['Actual steps recorded','Best recorded validation loss'],interaction:[specs.value.find(s=>s.key===xParam.value)?.label||'Parameter',specs.value.find(s=>s.key===yParam.value)?.label||'Parameter']}[view.value]))
const chartData=computed(()=>{
 if(view.value==='curves') return {datasets:chosen.value.map((t,i)=>({label:`Trial ${t.number} · ${t.status}`,data:t.checkpoints.map(p=>({x:p.step,y:p.loss,trial:t,checkpoint:p})),showLine:true,borderColor:palette[i],backgroundColor:palette[i],borderWidth:2,pointRadius:t.checkpoints.map(p=>p.step===t.best_step?6:3),pointStyle:t.checkpoints.map((p,j)=>t.status==='pruned' && j===t.checkpoints.length-1?'triangle':p.step===t.best_step?'rectRot':j===t.checkpoints.length-1?'rect':'circle'),tension:0}))}
 const list=eligible.value.filter(t=>view.value==='interaction' ? Number.isFinite(param(t,xParam.value)) && Number.isFinite(param(t,yParam.value)) : view.value==='best' ? Number.isFinite(t.planned_steps) && Number.isFinite(t.best_step) : Number.isFinite(t.actual_steps) && Number.isFinite(t.best_loss))
 return {datasets:[{label:'Trials',data:list.map(t=>({x:view.value==='best'?t.planned_steps:view.value==='cost'?t.actual_steps:param(t,xParam.value),y:view.value==='best'?t.best_step:view.value==='cost'?t.best_loss:param(t,yParam.value),trial:t})),backgroundColor:list.map(t=>pointColor(t.best_loss,list)),pointStyle:list.map(t=>t.status==='pruned'?'triangle':'circle'),pointRadius:5,pointHoverRadius:7}]}
})
const yValues=computed(()=>chartData.value.datasets.flatMap(d=>d.data.map(p=>p.y)).filter(Number.isFinite))
watch(yValues,values=>emit('values',values),{immediate:true})
const xLog=computed(()=>view.value==='interaction' && specs.value.find(s=>s.key===xParam.value)?.log)
const options=computed(()=>({responsive:true,maintainAspectRatio:false,plugins:{legend:{display:view.value==='curves',labels:{color:'#c6bfcd',boxWidth:12}},tooltip:{callbacks:{label:ctx=>{const t=ctx.raw.trial;return `Trial ${t.number} · ${t.status} · ${axisLabel.value[0]}: ${formatParameter(ctx.parsed.x)} · ${axisLabel.value[1]}: ${formatParameter(ctx.parsed.y)} · best loss: ${formatParameter(t.best_loss)}`}}}},scales:{x:{type:xLog.value?'logarithmic':'linear',title:{display:true,text:axisLabel.value[0],color:'#aaa3b3'},ticks:{color:'#aaa3b3',maxTicksLimit:5},grid:{color:'rgba(129,119,145,.13)'}},y:{type:props.scale,min:props.bounds?.min,max:props.bounds?.max,title:{display:true,text:axisLabel.value[1],color:'#aaa3b3'},ticks:{color:'#aaa3b3',maxTicksLimit:5},grid:{color:'rgba(129,119,145,.13)'}}}}))
async function load(){busy.value=true;error.value='';try{data.value=await props.api(`/projects/${props.projectId}/optimizations/${props.study.id}/analysis`);const ranked=data.value.trials.filter(t=>t.status==='completed').sort((a,b)=>a.best_loss-b.best_loss);selected.value=selected.value.filter(id=>data.value.trials.some(t=>t.id===id));if(!selected.value.length)selected.value=ranked.slice(0,3).map(t=>t.id);if(!specs.value.some(s=>s.key===xParam.value))xParam.value=specs.value[0]?.key||'';if(!specs.value.some(s=>s.key===yParam.value))yParam.value=specs.value[1]?.key||specs.value[0]?.key||'';importance.value=null}catch(e){error.value=e.message}finally{busy.value=false}}
async function loadImportance(){importanceBusy.value=true;error.value='';try{importance.value=await props.api(`/projects/${props.projectId}/optimizations/${props.study.id}/importance`)}catch(e){error.value=e.message}finally{importanceBusy.value=false}}
watch(()=>props.study.id,()=>{data.value=null;importance.value=null;selected.value=[]})
watch(()=>props.view,value=>{if(['curves','best','cost','interaction'].includes(value) && !data.value && !busy.value)void load();if(value==='importance' && !importance.value && !importanceBusy.value)void loadImportance()}, {immediate:true})
</script>
<template>
<div v-if="active">
  <div v-if="view!=='importance'" class="relative mt-4 h-56 w-full min-w-0">
    <Scatter v-if="data && chartData.datasets.some(d=>d.data.length)" :data="chartData" :options="options" role="img" :aria-label="`${axisLabel[1]} against ${axisLabel[0]}`"/>
    <div v-else class="flex h-full flex-col items-center justify-center gap-3 rounded-lg border border-dashed border-line p-4 text-center text-xs text-[#aaa3b3]" :role="busy ? 'status' : undefined"><span>{{ busy ? 'Loading recorded checkpoints…' : error || 'Select trials with recorded data to display this graph.' }}</span><button v-if="error && !busy" type="button" class="btn-secondary" @click="load">Try again</button></div>
  </div>
  <template v-if="data && view!=='importance'">
    <p class="mt-2 text-xs leading-relaxed text-[#aaa3b3]">{{ view==='curves' ? 'Diamonds mark the best checkpoint, squares the last, and triangles the last of a pruned trial.' : view==='best' ? 'Best recorded checkpoint versus the planned maximum; the saved adapter may use another checkpoint.' : view==='cost' ? 'Steps are the last reported optimizer step. Best recorded loss may differ from the selected checkpoint.' : 'Green indicates lower recorded loss; amber indicates higher. Other settings also vary.' }}</p>
    <UiAccordion class="mt-3" title="Graph filters" :description="`${eligible.length} matching trials · ${includePruned ? 'including pruned' : 'completed only'}`">
      <div class="space-y-3"><div class="flex flex-wrap items-end gap-3"><label class="label min-w-[180px] flex-1">Compare learning rates<select v-model="anchor" class="field"><option value="">All learning rates</option><option v-for="t in possible.filter(t=>Number.isFinite(param(t,'learning_rate')))" :key="t.id" :value="t.id">Within 2× trial {{ t.number }}</option></select></label><button type="button" class="btn-secondary" :disabled="busy" @click="load">Refresh results</button></div>
      <label class="flex items-center gap-2 text-xs text-[#aaa3b3]"><input v-model="includePruned" type="checkbox"/> Include pruned and unfinished trials</label>
      <div v-if="view==='curves'"><p class="mb-2 text-xs text-[#aaa3b3]">Choose up to six trials</p><div class="flex max-h-40 flex-wrap gap-x-4 gap-y-2 overflow-y-auto text-xs text-[#c6bfcd]"><label v-for="t in eligible" :key="t.id" class="flex items-center gap-1.5"><input v-model="selected" type="checkbox" :value="t.id" :disabled="!selected.includes(t.id) && chosen.length>=6"/> Trial {{ t.number }} <span class="text-[#8e8798]">({{ t.status }})</span></label><p v-if="!eligible.length">No matching checkpoint histories.</p></div></div>
      <div v-if="view==='interaction'" class="flex flex-wrap gap-3"><label class="label min-w-[150px] flex-1">Horizontal parameter<select v-model="xParam" class="field"><option v-for="s in specs" :key="s.key" :value="s.key">{{ s.label }}</option></select></label><label class="label min-w-[150px] flex-1">Vertical parameter<select v-model="yParam" class="field"><option v-for="s in specs" :key="s.key" :value="s.key">{{ s.label }}</option></select></label></div>
      <p class="text-xs leading-relaxed text-[#aaa3b3]">These results are observations, not predictions. Parameters change together, and checkpoints are recorded at intervals.</p></div>
    </UiAccordion>
  </template>
  <div v-if="view==='importance'" class="mt-4 flex min-h-56 flex-col justify-center"><p v-if="importanceBusy" class="text-center text-xs text-[#aaa3b3]" role="status">Calculating importance…</p><p v-else-if="error" class="text-center text-xs text-red-300" role="alert">{{ error }}</p><template v-else-if="importance"><p v-if="importance.message" class="text-center text-xs text-[#aaa3b3]">{{ importance.message }}</p><div v-else class="space-y-3"><div v-for="(value,key) in importance.importance" :key="key"><div class="flex justify-between text-xs"><span>{{ parameterSpecs.find(s=>s.key===key)?.label || key }}</span><span>{{ Math.round(value*100) }}%</span></div><div class="mt-1 h-1.5 rounded bg-[#393543]"><div class="h-full rounded bg-[#79bceb]" :style="{width:`${Math.max(0,Math.min(100,value*100))}%`}"></div></div></div></div><p class="mt-4 text-xs leading-relaxed text-[#aaa3b3]">PED-ANOVA · {{ importance.count }} completed trials. Relative estimates reflect this adaptive search, not causation; sparse coverage and pruning can bias them.</p></template><button type="button" class="btn-secondary mt-4 self-start" :disabled="importanceBusy" @click="loadImportance">Refresh importance</button></div>
</div>
</template>
