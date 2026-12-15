<script setup>
import { computed } from 'vue'
import { useCompactScreen } from './use-compact-screen.js'
const compact=useCompactScreen()
import { Bar, Doughnut } from 'vue-chartjs'
import { Chart as ChartJS, BarElement, ArcElement, CategoryScale, LinearScale, Tooltip } from 'chart.js'
ChartJS.register(BarElement, ArcElement, CategoryScale, LinearScale, Tooltip)
const props=defineProps({rows:{type:Array,default:()=>[]},label:{type:String,required:true},kind:{type:String,default:'bar'}})
const palette=['#78c6a3','#80a9df','#d1a1dc','#e6b77a','#76c6ca','#e18e91','#b2bc7e','#9e9ed6']
const values=computed(()=>props.rows.map(r=>Number(r.count)||0))
const total=computed(()=>values.value.reduce((a,b)=>a+b,0))
const displayName=name=>String(name||'Unknown').replaceAll('_',' ').replaceAll('-',' ')
const data=computed(()=>({labels:props.rows.map(r=>displayName(r.name)),datasets:[{label:props.label,data:values.value,backgroundColor:props.kind==='doughnut'?palette:'#80a9df',borderWidth:0,borderRadius:0,barThickness:20}]}))
const options=computed(()=>({responsive:true,maintainAspectRatio:false,cutout:'72%',indexAxis:'y',plugins:{legend:{display:false},tooltip:{cornerRadius:0,backgroundColor:'#232e28',padding:10}},...(props.kind==='bar'?{scales:{x:{beginAtZero:true,grid:{color:'rgba(129,119,145,.13)'},ticks:{color:'#8e8999',precision:0}},y:{grid:{display:false},ticks:{color:'#c2bccc',autoSkip:false,callback(value){const name=this.getLabelForValue(value);const limit=compact.value?14:24;return name.length>limit?'…'+name.slice(-(limit-1)):name}}}}}:{})}))
</script>
<template><div v-if="total" :class="kind==='doughnut' ? 'chart-breakdown' : ''"><div :class="kind==='doughnut' ? 'chart-breakdown__graphic relative h-36 w-36 shrink-0' : 'chart-frame h-48 w-full'"><component :is="kind==='doughnut' ? Doughnut : Bar" :data="data" :options="options" :aria-label="label" role="img"/><div v-if="kind==='doughnut'" class="pointer-events-none absolute inset-0 flex flex-col items-center justify-center"><strong class="text-xl">{{ total.toLocaleString() }}</strong><span class="text-[10px] text-[#9992a2]">total</span></div></div><ul v-if="kind==='doughnut'" class="chart-breakdown__legend min-w-0 flex-1 space-y-2"><li v-for="(row,i) in rows" :key="row.name" class="flex items-center gap-2 text-xs"><span class="h-2 w-2 shrink-0 rounded-full" :style="{background:palette[i%palette.length]}"></span><span class="min-w-0 flex-1 capitalize text-[#b3acbc]">{{ displayName(row.name) }}</span><strong>{{ row.count.toLocaleString() }}</strong></li></ul></div><div v-else class="flex h-36 items-center justify-center rounded-xl border border-dashed border-[#393344] text-xs text-[#918a9b]">No data recorded yet</div><div class="sr-only">{{ rows.map(r=>`${displayName(r.name)}: ${r.count}`).join(', ') }}</div></template>
