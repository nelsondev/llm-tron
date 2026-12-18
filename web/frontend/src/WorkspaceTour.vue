<script setup>
import {ref,computed,onMounted,onUnmounted,nextTick} from 'vue'
import { ArrowRightIcon, XMarkIcon } from '@heroicons/vue/24/outline'
const props=defineProps({hasProjectChat:{type:Boolean,default:false}})
const emit=defineEmits(['close','step'])
const allSteps=[
 {selector:'[data-tour="projects"]',sidebar:true,kicker:'01 · ORGANIZE',title:'Start with a project',text:'A project keeps the examples, training runs and evaluations for one task together.',action:'Use this + to create a project and give it a name.'},
 {selector:'[data-tour="models"]',sidebar:true,kicker:'02 · CHOOSE A MODEL',title:'Add a base model',text:'Register a model from Hugging Face. Your worker checks that it can load the model before you use it.',action:'Use this + to add a model and its revision.'},
 {selector:'[data-tour="worker"]',sidebar:true,kicker:'03 · CONNECT',title:'Your worker does the work',text:'The worker runs on your GPU machine and connects to this interface. Its connection and progress appear here.',action:'Open Settings to connect or manage a worker.'},
 {selector:'[data-tour="chat-project"]',sidebar:false,kicker:'04 · CHOOSE YOUR WORK',title:'Your project chat',text:'This conversation belongs to the project shown here. Its adapters and validator are available automatically.',action:'Open Chat from any project to try its models.'},
 {selector:'[data-tour="chat-model"]',sidebar:false,kicker:'05 · TRY IT OUT',title:'Choose a model to chat with',text:'Select a verified base model, then optionally choose a trained adapter beside it.',action:'Type a message below to send it to your connected worker.'},
 {selector:'[data-tour="chat-adapter"]',sidebar:false,kicker:'06 · YOUR RESULTS',title:'Try what you trained',text:'After a training run completes, its adapter can be selected here to try the trained behavior.',action:'No worker yet? Connect one in Settings when you are ready.'},
]
const steps=props.hasProjectChat ? allSteps : [...allSteps.slice(0,3),{selector:'[data-tour="projects"]',sidebar:true,kicker:'04 · EXPLORE',title:'Chat inside a project',text:'After creating a project, open it in the sidebar and choose Chat to try its models and adapters.',action:'Your project validator is available on each response.'}]
const index=ref(0),rect=ref(null),step=computed(()=>steps[index.value]),cardStyle=ref({}),arrowStyle=ref({}),arrowSide=ref('left')
const card=ref(null)
let pending,previousFocus
function measure(){
 const el=document.querySelector(step.value.selector), r=el?.getBoundingClientRect(), w=window.innerWidth,h=window.innerHeight
 if(!r || !r.width || !r.height || r.right<=0 || r.left>=w || r.bottom<=0 || r.top>=h){rect.value=null;cardStyle.value={};return}
 const pad=6, left=Math.max(8,r.left-pad),top=Math.max(8,r.top-pad),right=Math.min(w-8,r.right+pad),bottom=Math.min(h-8,r.bottom+pad)
 rect.value={top,left,width:right-left,height:bottom-top}
 const width=Math.min(340,w-32), height=250, gap=20
 let x,y,side
 if(right+gap+width<=w-12){x=right+gap;y=top;side='left'}
 else if(left-gap-width>=12){x=left-gap-width;y=top;side='right'}
 else if(bottom+gap+height<=h-12){x=left;y=bottom+gap;side='top'}
 else {x=left;y=top-gap-height;side='bottom'}
 x=Math.max(16,Math.min(x,w-width-16));y=Math.max(16,Math.min(y,h-height-16))
 cardStyle.value={left:x+'px',top:y+'px',right:'auto',bottom:'auto',width:width+'px'};arrowSide.value=side
 arrowStyle.value=(side==='left'||side==='right')?{top:Math.max(18,Math.min(210,top+rect.value.height/2-y))+'px'}:{left:Math.max(18,Math.min(width-18,left+rect.value.width/2-x))+'px'}
}
async function change(n){index.value=n;emit('step',steps[n].sidebar && innerWidth<1024);await nextTick();clearTimeout(pending);pending=setTimeout(()=>{const el=document.querySelector(step.value.selector);el?.scrollIntoView({block:'nearest',inline:'nearest',behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});measure();pending=setTimeout(measure,300)},180)}
function keys(e){
 if(e.key==='Tab'){const items=[...card.value.querySelectorAll('button:not(:disabled)')];const i=items.indexOf(document.activeElement);if(e.shiftKey && i<=0){e.preventDefault();items.at(-1)?.focus()}else if(!e.shiftKey && (i===-1 || i===items.length-1)){e.preventDefault();items[0]?.focus()}return}
 if(e.key==='Escape'){e.preventDefault();emit('close');return}
 if(e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || e.target?.closest('input,textarea,select,[contenteditable]'))return
 if(e.key==='ArrowRight' && index.value<steps.length-1){e.preventDefault();change(index.value+1)}
 if(e.key==='ArrowLeft' && index.value>0){e.preventDefault();change(index.value-1)}
}
onMounted(()=>{previousFocus=document.activeElement;nextTick(()=>card.value?.focus({preventScroll:true}));change(0);addEventListener('resize',measure);addEventListener('scroll',measure,true);addEventListener('keydown',keys)})
onUnmounted(()=>{clearTimeout(pending);removeEventListener('resize',measure);removeEventListener('scroll',measure,true);removeEventListener('keydown',keys);nextTick(()=>{if(previousFocus?.isConnected && (document.activeElement===document.body || !document.activeElement?.isConnected))previousFocus.focus({preventScroll:true})})})
</script>
<template>
 <div class="tour-overlay" role="dialog" aria-modal="true" :aria-label="`Workspace tour: ${step.title}`">
  <div v-if="rect" class="tour-spotlight" :style="{top:rect.top+'px',left:rect.left+'px',width:rect.width+'px',height:rect.height+'px'}"><span class="tour-spotlight__pulse"/></div><div v-else class="tour-dim"/>
  <div ref="card" class="tour-card" tabindex="-1" :style="cardStyle">
   <span v-if="rect" class="tour-card__arrow" :class="`tour-card__arrow--${arrowSide}`" :style="arrowStyle"/>
   <div class="tour-card__top"><span>{{ step.kicker }}</span><button type="button" aria-label="Skip tour" title="Skip tour" @click="emit('close')"><XMarkIcon/></button></div>
   <div aria-live="polite" aria-atomic="true"><h2>{{ step.title }}</h2><p>{{ step.text }}</p><div class="tour-card__action"><ArrowRightIcon/><span>{{ step.action }}</span></div></div>
   <div class="tour-card__footer"><div class="tour-card__dots" :aria-label="`Step ${index+1} of ${steps.length}`"><span v-for="(_,i) in steps" :key="i" :class="{active:i===index}"/></div><div class="tour-card__actions"><button v-if="index" type="button" class="tour-card__back" @click="change(index-1)">Back</button><button type="button" class="btn-primary" @click="index===steps.length-1 ? emit('close') : change(index+1)">{{ index===steps.length-1 ? 'Get started' : 'Next' }}</button></div></div>
  </div>
 </div>
</template>
