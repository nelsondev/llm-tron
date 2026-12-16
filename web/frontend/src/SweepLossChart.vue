<script setup>
import { computed } from 'vue'
import { Line } from 'vue-chartjs'
import { Chart as ChartJS, CategoryScale, LinearScale, PointElement, LineElement, Tooltip, Filler } from 'chart.js'
ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Tooltip, Filler)
const props=defineProps({runs:{type:Array,default:()=>[]},kind:{type:String,default:'sweep'}})
const points=computed(()=>props.runs.filter(r=>!r.deleted_at && r.status==='completed' && Number.isFinite(r.validation_loss) && Number.isInteger(r.validation_event_id)).slice().sort((a,b)=>a.validation_event_id-b.validation_event_id))
const minimum=computed(()=>Math.min(...points.value.map(r=>r.validation_loss)))
const chartData=computed(()=>({labels:points.value.map((_,i)=>String(i+1)),datasets:[{label:'Validation loss',data:points.value.map(r=>r.validation_loss),borderColor:'#79bceb',backgroundColor:'rgba(92, 166, 220, .13)',fill:true,tension:0,pointRadius:4,pointHoverRadius:6,pointBorderWidth:2,pointBorderColor:'#8cd4ff',pointBackgroundColor:points.value.map(r=>r.validation_loss===minimum.value?'#8fd9b2':'#1d2531'),borderWidth:2}]}))
const chartOptions=computed(()=>({responsive:true,maintainAspectRatio:false,interaction:{mode:'nearest',intersect:false},plugins:{legend:{display:false},tooltip:{backgroundColor:'#24212c',padding:12,callbacks:{title:items=>points.value[items[0].dataIndex]?.name || '',label:item=>`Validation loss: ${item.parsed.y.toFixed(4)}`,afterLabel:item=>{const r=points.value[item.dataIndex]; return [`Recorded: ${r.validation_recorded_at || 'Unknown'}`,`Steps: ${r.config.steps} · rank: ${r.config.lora_rank}`,`Learning rate: ${r.config.learning_rate} · seed: ${r.config.seed}`]}}}},scales:{x:{grid:{display:false},ticks:{color:'#aaa3b3',maxRotation:0,autoSkip:true},title:{display:true,text:'Completed results in recorded order →',color:'#aaa3b3'}},y:{grid:{color:'rgba(129,119,145,.16)'},ticks:{color:'#aaa3b3',maxTicksLimit:5},title:{display:true,text:'Validation loss',color:'#aaa3b3'}}}}))
</script>
<template>
  <section class="rounded-xl border border-line bg-[#171820] p-4">
    <div class="flex flex-wrap items-start justify-between gap-3"><div><h4 class="text-sm font-bold">Validation loss over the {{ kind }}</h4><p class="mt-1 text-xs leading-relaxed text-[#aaa3b3]">One result per completed {{ kind==='study' ? 'trial' : 'run' }}, in the order validation was recorded. Lower is better; each point may use different settings.<template v-if="kind==='study'"> Pruned and failed trials are not plotted.</template></p></div><span v-if="points.length" class="text-xs text-[#8fd9b2]">Lowest {{ minimum.toFixed(4) }}</span></div>
    <div v-if="points.length" class="mt-4 overflow-x-auto"><div class="h-56" :style="{minWidth: `${Math.max(380,points.length*35)}px`}"><Line :data="chartData" :options="chartOptions" :aria-label="`${kind} validation loss by recorded order`" role="img"/></div></div>
    <p v-else class="mt-4 rounded-lg border border-dashed border-line p-5 text-center text-xs text-[#aaa3b3]">Validation results will appear here as {{ kind==='study' ? 'trials' : 'runs' }} complete.</p>
    <p v-if="points.length>1" class="mt-2 text-xs text-[#aaa3b3]">Hover or tap a point for its {{ kind==='study' ? 'trial' : 'run' }} and settings. Scroll sideways to see all results.</p>
    <details v-if="points.length" class="mt-3 text-xs text-[#aaa3b3]"><summary class="cursor-pointer">View chronological results</summary><ol class="mt-2 space-y-1"><li v-for="(run,index) in points" :key="run.id">{{ index+1 }}. {{ run.name }} · {{ run.validation_loss.toFixed(4) }} · {{ run.validation_recorded_at }}</li></ol></details>
  </section>
</template>
