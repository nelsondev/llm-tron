<script setup>
defineProps({ step:{type:Number,required:true}, total:{type:Number,required:true}, label:{type:String,default:'Setup steps'}, labels:{type:Array,default:()=>[]} })
</script>
<template><div><div class="flex gap-2" role="progressbar" :aria-label="label" :aria-valuemin="1" :aria-valuemax="total" :aria-valuenow="step"><div v-for="n in total" :key="n" class="h-1 flex-1 rounded-full transition-colors duration-300" :class="n <= step ? 'bg-violet-500' : 'bg-[#393543]'"></div></div><div v-if="labels.length" class="wizard-steps"><span v-for="(name,index) in labels" :key="name" :class="{'wizard-steps__current': index+1===step}">{{ index+1 }}. {{ name }}</span></div><p v-else class="eyebrow mt-3">Step {{ step }} of {{ total }}</p></div></template>
