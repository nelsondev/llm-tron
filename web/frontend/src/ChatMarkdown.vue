<script setup>
import {computed, ref, watch, onUnmounted} from 'vue'
import {renderChatMarkdown} from './chat-markdown.js'
import {copyText} from './copy-text.js'
const props=defineProps({value:{type:String,default:''},streaming:{type:Boolean,default:false}})
const emit=defineEmits(['progress'])
const displayed=ref(props.streaming ? '' : props.value)
let frame=null,lastTime=null,credit=0
const reducedMotion=typeof window!=='undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)')
function tick(now){
 frame=null
 if(reducedMotion?.matches){displayed.value=props.value;emit('progress');lastTime=null;credit=0;return}
 const target=Array.from(props.value),shown=Array.from(displayed.value)
 if(!props.value.startsWith(displayed.value)){displayed.value=props.value;emit('progress');lastTime=null;credit=0;return}
 const remaining=target.length-shown.length
 if(remaining<=0){lastTime=null;credit=0;return}
 const elapsed=lastTime===null ? 16 : Math.min(now-lastTime,100);lastTime=now
 // Catch up quickly on larger network bursts while keeping small updates fluid.
 credit+=Math.max(100,remaining/0.35)*elapsed/1000
 const count=Math.min(remaining,Math.floor(credit));credit-=count
 if(count){displayed.value=target.slice(0,shown.length+count).join('');emit('progress')}
 if(count<remaining)frame=requestAnimationFrame(tick);else{lastTime=null;credit=0}
}
function update(){
 if(!props.streaming && frame===null){displayed.value=props.value;return}
 if(frame===null)frame=requestAnimationFrame(tick)
}
watch(()=>props.value,update,{immediate:true})
onUnmounted(()=>{if(frame!==null)cancelAnimationFrame(frame)})
const html=computed(()=>renderChatMarkdown(displayed.value))
async function copyCode(event){const button=event.target.closest('.chat-code__copy');if(!button || !event.currentTarget.contains(button))return;const code=button.closest('.chat-code')?.querySelector('pre code');if(!code)return;try{await copyText(code.textContent || '');button.textContent='Copied';setTimeout(()=>{if(button.isConnected)button.textContent='Copy'},1800)}catch{button.textContent='Could not copy';setTimeout(()=>{if(button.isConnected)button.textContent='Copy'},1800)}}
</script>
<template><div class="chat-markdown" @click="copyCode" v-html="html"/></template>
