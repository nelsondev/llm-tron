<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { XMarkIcon } from '@heroicons/vue/24/outline'
defineProps({ title:{type:String,required:true}, eyebrow:{type:String,default:'Workspace'}, wide:{type:Boolean,default:false} })
defineEmits(['close'])
const dialog=ref(null)
let previousFocus=null
const focusable='a[href],button:not(:disabled),input:not(:disabled):not([type="hidden"]),select:not(:disabled),textarea:not(:disabled),[tabindex]:not([tabindex="-1"])'
function trapTab(event){
  if(event.key!=='Tab')return
  const items=[...dialog.value.querySelectorAll(focusable)].filter(el=>el.getClientRects().length && !el.closest('[inert]'))
  if(!items.length){event.preventDefault();dialog.value.focus({preventScroll:true});return}
  const index=items.indexOf(document.activeElement)
  if(event.shiftKey && index<=0){event.preventDefault();items[items.length-1].focus({preventScroll:true})}
  else if(!event.shiftKey && (index===-1 || index===items.length-1)){event.preventDefault();items[0].focus({preventScroll:true})}
}
onMounted(async()=>{previousFocus=document.activeElement;await nextTick();if(dialog.value && !dialog.value.contains(document.activeElement))dialog.value.focus({preventScroll:true})})
onBeforeUnmount(()=>{const target=previousFocus;nextTick(()=>{if(target?.isConnected && (document.activeElement===document.body || !document.activeElement?.isConnected))target.focus({preventScroll:true})})})
</script>
<template>
  <div class="dialog-overlay" @click.self="$emit('close')" @keydown.esc.stop="$emit('close')" @keydown.tab="trapTab">
    <div ref="dialog" role="dialog" aria-modal="true" :aria-label="title" tabindex="-1" :class="wide ? 'max-w-4xl' : 'max-w-lg'" class="retro-dialog w-full border bg-[#191821]">
      <div class="dialog-header flex items-start justify-between gap-3"><div><p class="eyebrow mb-2">{{ eyebrow }}</p><h2 class="text-[18px] font-bold tracking-tight">{{ title }}</h2></div><button type="button" class="icon-control dialog-close" aria-label="Close dialog" @click="$emit('close')"><XMarkIcon class="h-5 w-5"/></button></div>
      <div class="dialog-content"><slot /></div>
      <div v-if="$slots.actions" class="dialog-footer"><slot name="actions" /></div>
    </div>
  </div>
</template>
