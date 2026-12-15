<script setup>
import { computed } from 'vue'
import { Bar } from 'vue-chartjs'
import { Chart as ChartJS, BarElement, CategoryScale, LinearScale, Tooltip, Legend } from 'chart.js'
import DashboardChart from './DashboardChart.vue'
import { useCompactScreen } from './use-compact-screen.js'
const compact=useCompactScreen()
ChartJS.register(BarElement,CategoryScale,LinearScale,Tooltip,Legend)
const props=defineProps({metrics:{type:Object,required:true}})
const origins=computed(()=>Object.entries(props.metrics.label_origins || {}).map(([name,count])=>({name,count})))
const reviews=computed(()=>Object.entries(props.metrics.review_states || {}).map(([name,count])=>({name,count})))
const buckets=['0–100','101–500','501–2k','2k–10k','10k+']
const inputLengths=computed(()=>props.metrics.input_lengths || [0,0,0,0,0]), outputLengths=computed(()=>props.metrics.output_lengths || [0,0,0,0,0])
const data=computed(()=>({labels:buckets,datasets:[{label:'Input',data:inputLengths.value,backgroundColor:'#80a9df',borderRadius:0},{label:'Output',data:outputLengths.value,backgroundColor:'#d1a1dc',borderRadius:0}]}))
const options=computed(()=>({responsive:true,maintainAspectRatio:false,indexAxis:compact.value?'y':'x',plugins:{legend:{labels:{color:'#b2aabb',boxWidth:10,padding:16}},tooltip:{cornerRadius:0}},scales:{x:{beginAtZero:true,grid:{display:compact.value,color:'#302d3b'},ticks:{color:'#aaa3b3',precision:0,maxTicksLimit:5,maxRotation:0}},y:{beginAtZero:true,grid:{display:!compact.value,color:'#302d3b'},ticks:{color:'#aaa3b3',precision:0}}}}))
</script>
<template><div class="mb-5 grid gap-4 xl:grid-cols-[1.4fr_1fr_1fr]"><section class="panel p-5"><h2 class="section-title">Example lengths</h2><p class="mt-1 text-xs text-[#aaa3b3]">Characters per input and output, not model tokens</p><div class="chart-frame chart-frame--lengths mt-4"><Bar :data="data" :options="options" role="img" aria-label="Example length distribution"/></div><p class="sr-only">{{ buckets.map((b,i)=>`${b} characters: ${inputLengths[i]} inputs, ${outputLengths[i]} outputs`).join('; ') }}</p></section><section class="panel p-5"><h2 class="section-title">Review status</h2><p class="mt-1 text-xs text-[#aaa3b3]">Working examples</p><div class="mt-5"><DashboardChart :rows="reviews" label="Review status" kind="doughnut"/></div></section><section class="panel p-5"><h2 class="section-title">Label origin</h2><p class="mt-1 text-xs text-[#aaa3b3]">Reported provenance</p><div class="mt-5"><DashboardChart :rows="origins" label="Label origin" kind="doughnut"/></div></section></div></template>
