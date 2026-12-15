<script setup>
import { computed } from 'vue'
import { Bar } from 'vue-chartjs'
import { Chart as ChartJS, BarElement, CategoryScale, LinearScale, Tooltip } from 'chart.js'
ChartJS.register(BarElement, CategoryScale, LinearScale, Tooltip)
const props=defineProps({labels:{type:Array,default:()=>[]}, values:{type:Array,default:()=>[]}, label:{type:String,default:'Examples'}})
const data=computed(()=>({labels:props.labels,datasets:[{label:props.label,data:props.values,backgroundColor:'#80a9df',borderRadius:0}]}))
const options={responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false},tooltip:{cornerRadius:0}},scales:{x:{ticks:{color:'#aaa3b3'},grid:{display:false}},y:{beginAtZero:true,ticks:{color:'#aaa3b3',precision:0},grid:{color:'#302d3b'}}}}
</script>
<template><div class="chart-frame h-48"><Bar v-if="labels.length" :data="data" :options="options" :aria-label="label" role="img" /><p v-else class="pt-12 text-center text-xs text-[#aaa3b3]">No activity recorded yet.</p></div><div class="sr-only">{{ labels.map((v,i)=>`${v}: ${values[i]}`).join(', ') }}</div></template>
