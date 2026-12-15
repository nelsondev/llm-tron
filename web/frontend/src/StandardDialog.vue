<script setup>
import { XMarkIcon } from '@heroicons/vue/24/outline'
defineProps({ title:{type:String,required:true}, eyebrow:{type:String,default:'Workspace'}, wide:{type:Boolean,default:false} })
defineEmits(['close'])
</script>
<template>
  <div class="dialog-overlay" @click.self="$emit('close')" @keydown.esc.stop="$emit('close')">
    <div role="dialog" aria-modal="true" :aria-label="title" :class="wide ? 'max-w-4xl' : 'max-w-lg'" class="retro-dialog w-full border bg-[#191821]">
      <div class="dialog-header flex items-start justify-between gap-3"><div><p class="eyebrow mb-2">{{ eyebrow }}</p><h2 class="text-[18px] font-bold tracking-tight">{{ title }}</h2></div><button type="button" class="icon-control dialog-close" aria-label="Close dialog" @click="$emit('close')"><XMarkIcon class="h-5 w-5"/></button></div>
      <div class="dialog-content"><slot /></div>
      <div v-if="$slots.actions" class="dialog-footer"><slot name="actions" /></div>
    </div>
  </div>
</template>
