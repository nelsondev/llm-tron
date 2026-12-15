<script setup>
import { nextTick, onMounted, onUnmounted, ref } from 'vue'
import { EllipsisHorizontalIcon } from '@heroicons/vue/24/outline'
const props=defineProps({label:{type:String,required:true},width:{type:Number,default:256}})
const opened=ref(false), trigger=ref(null), popup=ref(null), position=ref({top:0,left:0,width:props.width})
async function toggle(){if(opened.value){close();return}opened.value=true;await nextTick();positionMenu()}
function positionMenu(){if(!trigger.value || !popup.value)return;const rect=trigger.value.getBoundingClientRect(),w=Math.min(props.width,window.innerWidth-16),h=popup.value.offsetHeight;position.value={width:w,left:Math.max(8,Math.min(window.innerWidth-w-8,rect.right-w)),top:Math.max(8,rect.bottom+6+h<=window.innerHeight-8?rect.bottom+6:rect.top-h-6)}}
function close(){opened.value=false}
function outside(event){if(opened.value && !trigger.value?.contains(event.target) && !popup.value?.contains(event.target))close()}
function keyboard(event){if(opened.value && event.key==='Escape'){event.preventDefault();close();trigger.value?.focus()}}
function scroll(event){if(opened.value && !popup.value?.contains(event.target))close()}
onMounted(()=>{document.addEventListener('pointerdown',outside);document.addEventListener('keydown',keyboard);document.addEventListener('scroll',scroll,true);window.addEventListener('resize',close)})
onUnmounted(()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',keyboard);document.removeEventListener('scroll',scroll,true);window.removeEventListener('resize',close)})
</script>
<template><button ref="trigger" type="button" class="icon-control" :aria-label="label" :title="label" :aria-expanded="opened" aria-haspopup="true" @click="toggle"><EllipsisHorizontalIcon class="h-5 w-5"/></button><Teleport to="body"><div v-if="opened" ref="popup" class="submenu" :style="{left:position.left+'px',top:position.top+'px',width:position.width+'px'}"><slot :close="close"/></div></Teleport></template>
