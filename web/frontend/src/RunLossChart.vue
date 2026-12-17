<script setup>
import { computed } from 'vue'
import { Line } from 'vue-chartjs'
import { Chart as ChartJS, LinearScale, PointElement, LineElement, Tooltip } from 'chart.js'
ChartJS.register(LinearScale,PointElement,LineElement,Tooltip)
const props=defineProps({events:{type:Array,default:()=>[]}})
const series=computed(()=>{const train=[],validation=[];for(const event of props.events){try{const x=JSON.parse(event.message), step=x.step;if(typeof step==='number'&&Number.isFinite(step)&&step>=0){if(typeof x.loss==='number'&&Number.isFinite(x.loss))train.push({x:step,y:x.loss});if(typeof x.validation_loss==='number'&&Number.isFinite(x.validation_loss))validation.push({x:step,y:x.validation_loss})}}catch{}}return {train,validation}})
const data=computed(()=>({datasets:[{label:'Training loss',data:series.value.train,borderColor:'#7cc8ef',backgroundColor:'#7cc8ef',pointRadius:2,tension:0},{label:'Validation loss',data:series.value.validation,borderColor:'#a6d9b5',backgroundColor:'#a6d9b5',pointRadius:4,tension:0}]}))
const options={responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false},tooltip:{backgroundColor:'#24212c'}},scales:{x:{type:'linear',grid:{display:false},ticks:{color:'#aaa3b3',maxTicksLimit:5},title:{display:true,text:'Training step',color:'#aaa3b3'}},y:{grid:{color:'rgba(129,119,145,.16)'},ticks:{color:'#aaa3b3',maxTicksLimit:5},title:{display:true,text:'Loss',color:'#aaa3b3'}}}}
</script>
<template><div v-if="series.train.length || series.validation.length"><div class="flex flex-wrap gap-4 text-xs text-[#aaa3b3]"><span v-if="series.train.length"><span class="mr-1 text-[#7cc8ef]">●</span> Training</span><span v-if="series.validation.length"><span class="mr-1 text-[#a6d9b5]">●</span> Validation</span></div><div class="relative mt-3 h-48 min-w-0"><Line :data="data" :options="options" aria-label="Recent training and validation loss by step" role="img"/></div><p class="mt-2 text-xs text-[#8f8999]">Based on the most recent recorded events; older points may not be shown.</p></div><p v-else class="text-xs text-[#aaa3b3]">Loss data will appear once it is recorded.</p></template>
