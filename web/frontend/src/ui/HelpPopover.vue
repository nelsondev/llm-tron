<script setup>
import { nextTick, onMounted, onUnmounted, ref } from 'vue'
import { QuestionMarkCircleIcon } from '@heroicons/vue/24/outline'
const props=defineProps({label:{type:String,default:'More information'}})
const open=ref(false), trigger=ref(null), popup=ref(null), position=ref({top:0,left:0,width:288})
async function toggle(){
  if(open.value){open.value=false;return}
  open.value=true
  await nextTick()
  const rect=trigger.value.getBoundingClientRect(), width=Math.min(288,window.innerWidth-16), height=popup.value.offsetHeight
  position.value={width,left:Math.max(8,Math.min(rect.left,window.innerWidth-width-8)),top:Math.max(8,rect.bottom+6+height<=window.innerHeight-8?rect.bottom+6:rect.top-height-6)}
}
function outside(event){if(open.value && !trigger.value?.contains(event.target) && !popup.value?.contains(event.target))open.value=false}
function keydown(event){if(open.value && event.key==='Escape'){open.value=false;trigger.value?.focus()}}
function scroll(event){if(open.value && !popup.value?.contains(event.target))open.value=false}
onMounted(()=>{document.addEventListener('pointerdown',outside);document.addEventListener('keydown',keydown);document.addEventListener('scroll',scroll,true);window.addEventListener('resize',scroll)})
onUnmounted(()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',keydown);document.removeEventListener('scroll',scroll,true);window.removeEventListener('resize',scroll)})
</script>
<template><span class="help-popover"><button ref="trigger" type="button" class="help-popover__trigger" :aria-label="props.label" :aria-expanded="open" @click.prevent.stop="toggle"><QuestionMarkCircleIcon class="h-4 w-4"/></button><Teleport to="body"><span v-if="open" ref="popup" role="note" class="help-popover__content" :style="{left:position.left+'px',top:position.top+'px',width:position.width+'px'}"><slot/></span></Teleport></span></template>
