<script setup>
import { computed, ref } from 'vue'
import { useCompactScreen } from './use-compact-screen.js'
const compact=useCompactScreen()
import { Line } from 'vue-chartjs'
import { Chart as ChartJS, CategoryScale, LinearScale, LineElement, PointElement, Filler, Tooltip } from 'chart.js'
ChartJS.register(CategoryScale, LinearScale, LineElement, PointElement, Filler, Tooltip)
const props=defineProps({days:{type:Array,default:()=>[]}})
const metric=ref('step_events'), range=ref(30)
const visibleDays=computed(()=>props.days.slice(-Number(range.value)))
const metrics=[{key:'step_events',label:'Step events',description:'Recorded training step log events'}, {key:'completed_runs',label:'Completed runs',description:'Training attempts completed'}, {key:'examples',label:'Examples added',description:'Working examples added'}, {key:'evaluations',label:'Evaluations completed',description:'Standalone evaluations completed'}, {key:'worker_seconds',label:'Worker time',description:'Completed attempt duration, assigned to its finish day'}]
const selected=computed(()=>metrics.find(m=>m.key===metric.value))
const values=computed(()=>visibleDays.value.map(d=>metric.value==='worker_seconds' ? d.worker_seconds/3600 : d[metric.value]))
const total=computed(()=>values.value.reduce((a,b)=>a+Number(b||0),0))
const data=computed(()=>({labels:visibleDays.value.map(d=>d.day),datasets:[{label:selected.value.label,data:values.value,borderColor:'#80a9df',backgroundColor:'rgba(128,169,223,.14)',fill:true,tension:.35,pointRadius:2,pointHoverRadius:5,borderWidth:2}]}))
const options=computed(()=>({responsive:true,maintainAspectRatio:false,interaction:{mode:'index',intersect:false},plugins:{legend:{display:false},tooltip:{cornerRadius:0,backgroundColor:'#232e28',titleColor:'#eee8f7',bodyColor:'#c7b5ec',padding:10}},scales:{x:{grid:{display:false},ticks:{color:'#8e8999',maxTicksLimit:compact.value?4:6,maxRotation:0,callback(value){const d=this.getLabelForValue(value);return d.slice(5)}}},y:{beginAtZero:true,grid:{color:'rgba(129,119,145,.13)'},ticks:{color:'#8e8999',maxTicksLimit:4}}}}))
</script>
<template><div class="flex flex-wrap items-start justify-between gap-3"><div><p class="text-xs text-[#aaa3b3]">{{ selected.description }} · last {{ range }} days, UTC</p><p class="display mt-2 text-2xl font-bold">{{ metric==='worker_seconds' ? total.toFixed(1)+' h' : total.toLocaleString() }}</p></div><label class="sr-only" for="activity-metric">Activity metric</label><div class="chart-controls flex flex-wrap gap-2"><label class="sr-only" for="activity-range">Date range</label><select id="activity-range" v-model="range" class="field w-auto text-xs"><option :value="7">Last 7 days</option><option :value="30">Last 30 days</option></select><select id="activity-metric" v-model="metric" class="field w-auto text-xs"><option v-for="m in metrics" :key="m.key" :value="m.key">{{ m.label }}</option></select></div></div><div class="chart-frame chart-frame--activity mt-4"><Line v-if="days.length" :data="data" :options="options" :aria-label="`${selected.label} by day`" role="img" /><p v-else class="pt-12 text-center text-xs text-[#aaa3b3]">No daily activity available yet.</p></div><div class="sr-only">{{ visibleDays.map((d,i)=>`${d.day}: ${values[i]}`).join(', ') }}</div></template>
