<script setup>
import { ChevronDownIcon, PlusIcon } from '@heroicons/vue/24/outline'
defineProps({ title:{type:String,required:true}, icon:{type:[Object,Function],required:true}, expanded:{type:Boolean,required:true}, addLabel:{type:String,required:true}, id:{type:String,required:true}, tourId:{type:String,default:''} })
defineEmits(['toggle','add'])
</script>
<template>
  <div class="relative">
    <button type="button" class="nav-item nav-link mb-0 w-full pr-20" :aria-expanded="expanded" :aria-controls="id" @click="$emit('toggle')"><component :is="icon" class="h-[17px] w-[17px] shrink-0"/> {{ title }}</button>
    <button type="button" :data-tour="tourId || undefined" class="sidebar-add" :title="addLabel" :aria-label="addLabel" @click="$emit('add')"><PlusIcon class="h-4 w-4"/></button>
    <button type="button" class="sidebar-expand" :aria-expanded="expanded" :aria-controls="id" :aria-label="`${expanded ? 'Collapse' : 'Show'} ${title.toLowerCase()}`" @click="$emit('toggle')"><ChevronDownIcon class="h-4 w-4 transition-transform" :class="expanded ? '' : '-rotate-90'"/></button>
  </div>
  <div v-if="expanded" :id="id" class="sidebar-nested sidebar-models sidebar-dropdown" :aria-label="title"><slot /></div>
</template>
