<script setup>
import { ref } from 'vue'
import { ArrowUpTrayIcon, DocumentTextIcon } from '@heroicons/vue/24/outline'
defineProps({ modelValue:{type:Object,default:null}, accept:{type:String,default:'.jsonl,.json'} })
const emit=defineEmits(['update:modelValue'])
const dragging=ref(false)
function drop(event) { dragging.value=false; const file=event.dataTransfer?.files?.[0]; if(file) emit('update:modelValue',file) }
function select(event) { emit('update:modelValue',event.target.files?.[0] || null) }
function size(file) { return file.size >= 1048576 ? `${(file.size / 1048576).toFixed(2)} MiB` : `${Math.max(1,Math.ceil(file.size / 1024))} KiB` }
</script>
<template><label class="file-drop" :class="{'file-drop--active':dragging}" @dragenter.prevent="dragging=true" @dragover.prevent="dragging=true" @dragleave.prevent="dragging=false" @drop.prevent="drop"><input type="file" class="file-drop__input" :accept="accept" @change="select"/><span class="file-drop__icon"><DocumentTextIcon v-if="modelValue" class="h-5 w-5"/><ArrowUpTrayIcon v-else class="h-5 w-5"/></span><span v-if="modelValue" class="file-drop__name">{{ modelValue.name }}</span><span v-else class="file-drop__name">Drop your file here <span>or browse</span></span><span class="file-drop__hint">{{ modelValue ? `${size(modelValue)} · click or drop to replace` : 'JSONL · up to 6 MiB' }}</span></label></template>
