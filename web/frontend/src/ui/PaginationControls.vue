<script setup>
import { computed } from 'vue'
const props=defineProps({modelValue:{type:Number,required:true},total:{type:Number,required:true},pageSize:{type:Number,required:true},label:{type:String,default:'items'}})
const emit=defineEmits(['update:modelValue'])
const pages=computed(()=>Math.max(1,Math.ceil(props.total/props.pageSize)))
</script>
<template><div v-if="total>pageSize" class="pagination-controls"><button type="button" class="btn-secondary" :disabled="modelValue<=1" @click="emit('update:modelValue',modelValue-1)">Previous</button><span>Page {{ modelValue }} of {{ pages }} · {{ total }} {{ label }}</span><button type="button" class="btn-secondary" :disabled="modelValue>=pages" @click="emit('update:modelValue',modelValue+1)">Next</button></div></template>
