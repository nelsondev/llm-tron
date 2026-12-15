<script setup>
import { ListBulletIcon, Squares2X2Icon } from '@heroicons/vue/24/outline'
defineProps({modelValue:{type:String,required:true},label:{type:String,default:'View'}})
defineEmits(['update:modelValue'])
</script>
<template><div class="view-toggle" role="group" :aria-label="label"><button type="button" :aria-pressed="modelValue==='list'" aria-label="List view" title="List view" :class="{'view-toggle__active':modelValue==='list'}" @click="$emit('update:modelValue','list')"><ListBulletIcon class="h-4 w-4"/></button><button type="button" :aria-pressed="modelValue==='grid'" aria-label="Grid view" title="Grid view" :class="{'view-toggle__active':modelValue==='grid'}" @click="$emit('update:modelValue','grid')"><Squares2X2Icon class="h-4 w-4"/></button></div></template>
