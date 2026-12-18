<script setup>
import {ref,computed,onMounted,onUnmounted,nextTick} from 'vue'
import { ArrowRightIcon, XMarkIcon } from '@heroicons/vue/24/outline'
import {tourSteps,placeTourCard} from './workspace-tour.js'
const props=defineProps({hasProject:{type:Boolean,default:false}})
const emit=defineEmits(['close','step'])
const steps=tourSteps(props.hasProject),index=ref(0),step=computed(()=>steps[index.value])
const rect=ref(null),cardStyle=ref({}),arrowStyle=ref({}),arrowSide=ref(null),card=ref(null)
let pending=null,observer=null,mutationObserver=null,previousFocus=null,previousInert=false,appRoot=null,sequence=0
function measure(){
 const el=document.querySelector(`[data-tour="${step.value.target}"]`),r=el?.getBoundingClientRect(),w=window.innerWidth,h=window.innerHeight
 if(!r || !r.width || !r.height || r.right<=0 || r.left>=w || r.bottom<=0 || r.top>=h){rect.value=null;cardStyle.value={};return false}
 const pad=6,left=Math.max(8,r.left-pad),top=Math.max(8,r.top-pad),right=Math.min(w-8,r.right+pad),bottom=Math.min(h-8,r.bottom+pad)
 rect.value={left,top,width:right-left,height:bottom-top}
 const size=card.value?.getBoundingClientRect(),placement=placeTourCard({...rect.value,right,bottom},{width:Math.min(340,w-24),height:size?.height || 260},{width:w,height:h})
 cardStyle.value={left:`${placement.x}px`,top:`${placement.y}px`,right:'auto',bottom:'auto',width:`${placement.width}px`}
 arrowSide.value=placement.side
 arrowStyle.value=placement.side ? (['left','right'].includes(placement.side)?{top:`${placement.arrow}px`}:{left:`${placement.arrow}px`}) : {}
 return true
}
async function change(n){
 if(n<0 || n>=steps.length)return
 const current=++sequence;clearTimeout(pending);index.value=n;rect.value=null;cardStyle.value={};emit('step',steps[n]);await nextTick()
 const started=Date.now();let scrolled=false
 function locate(){
  if(current!==sequence)return
  const el=document.querySelector(`[data-tour="${steps[n].target}"]`)
  if(el && !scrolled){el.scrollIntoView({block:'nearest',inline:'nearest',behavior:'auto'});scrolled=true}
  measure()
  if(Date.now()-started<3000)pending=setTimeout(locate,150)
 }
 locate()
}
function keys(e){
 if(e.key==='Tab'){const items=[...card.value.querySelectorAll('button:not(:disabled)')],i=items.indexOf(document.activeElement);if(e.shiftKey && i<=0){e.preventDefault();items.at(-1)?.focus()}else if(!e.shiftKey && (i===-1 || i===items.length-1)){e.preventDefault();items[0]?.focus()}return}
 if(e.key==='Escape'){e.preventDefault();emit('close');return}
 if(e.altKey || e.ctrlKey || e.metaKey || e.shiftKey)return
 if(e.key==='ArrowRight' && index.value<steps.length-1){e.preventDefault();change(index.value+1)}
 if(e.key==='ArrowLeft' && index.value>0){e.preventDefault();change(index.value-1)}
}
function resize(){emit('step',step.value);nextTick(measure)}
onMounted(()=>{
 previousFocus=document.activeElement;appRoot=document.getElementById('app');if(appRoot){previousInert=appRoot.inert;appRoot.inert=true}
 nextTick(()=>card.value?.focus({preventScroll:true}));change(0)
 addEventListener('resize',resize);addEventListener('scroll',measure,true);addEventListener('keydown',keys)
 if(window.ResizeObserver){observer=new ResizeObserver(measure);if(card.value)observer.observe(card.value)}
 if(window.MutationObserver && appRoot){mutationObserver=new MutationObserver(()=>{if(rect.value)return;const el=document.querySelector(`[data-tour="${step.value.target}"]`);if(el){el.scrollIntoView({block:'nearest',inline:'nearest',behavior:'auto'});measure()}});mutationObserver.observe(appRoot,{childList:true,subtree:true})}
})
onUnmounted(()=>{
 sequence++;clearTimeout(pending);observer?.disconnect();mutationObserver?.disconnect();removeEventListener('resize',resize);removeEventListener('scroll',measure,true);removeEventListener('keydown',keys)
 if(appRoot)appRoot.inert=previousInert
 nextTick(()=>{if(previousFocus?.isConnected)previousFocus.focus({preventScroll:true})})
})
</script>
<template>
 <Teleport to="body"><div class="tour-overlay" role="dialog" aria-modal="true" aria-labelledby="tour-title" aria-describedby="tour-description">
  <div v-if="rect" class="tour-spotlight" :style="{top:rect.top+'px',left:rect.left+'px',width:rect.width+'px',height:rect.height+'px'}"><span class="tour-spotlight__pulse"/></div><div v-else class="tour-dim"/>
  <div ref="card" class="tour-card" tabindex="-1" :style="cardStyle">
   <span v-if="rect && arrowSide" class="tour-card__arrow" :class="`tour-card__arrow--${arrowSide}`" :style="arrowStyle"/>
   <div class="tour-card__top"><span>WORKSPACE TOUR · {{ index+1 }} / {{ steps.length }}</span><button type="button" aria-label="Skip tour" title="Skip tour" @click="emit('close')"><XMarkIcon/></button></div>
   <div aria-live="polite" aria-atomic="true"><h2 id="tour-title">{{ step.title }}</h2><p id="tour-description">{{ step.text }}</p><div class="tour-card__action"><ArrowRightIcon/><span>{{ step.action }}</span></div></div>
   <div class="tour-card__footer"><div class="tour-card__dots" :aria-label="`Step ${index+1} of ${steps.length}`"><span v-for="(_,i) in steps" :key="i" :class="{active:i===index}"/></div><div class="tour-card__actions"><button v-if="index" type="button" class="tour-card__back" @click="change(index-1)">Back</button><button type="button" class="btn-primary" @click="index===steps.length-1 ? emit('close') : change(index+1)">{{ index===steps.length-1 ? 'Finish' : 'Next' }}</button></div></div>
  </div>
 </div></Teleport>
</template>
