<script setup>
import { computed } from 'vue'
import { formatExample } from './example-format.js'
const props=defineProps({value:{type:[String,Number,Boolean,Object,Array],default:''}})
const display=computed(()=>formatExample(typeof props.value==='string' ? props.value : JSON.stringify(props.value,null,2) ?? ''))
</script>
<template><pre v-if="display.lang!=='text'" class="example-code max-h-48 overflow-auto whitespace-pre-wrap break-words font-mono text-xs leading-relaxed" v-html="display.html"></pre><pre v-else class="max-h-48 overflow-auto whitespace-pre-wrap break-words font-sans text-xs leading-relaxed text-[#d0cad6]">{{ display.text }}</pre></template>
