<script setup>
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { HandThumbDownIcon, HandThumbUpIcon, ArrowUturnLeftIcon, ArrowRightIcon } from '@heroicons/vue/24/outline'
import StandardDialog from './StandardDialog.vue'
import UiButton from './ui/UiButton.vue'
const FormattedValue=defineAsyncComponent(()=>import('./FormattedValue.vue'))
const props=defineProps({projectId:[String,Number],api:Function})
const emit=defineEmits(['close','changed'])
const filter=ref('pending'), queue=ref([]), counts=ref({pending:0,approved:0,rejected:0}), loading=ref(false), busy=ref(false), error=ref(''), exhausted=ref(false), last=ref(null)
const current=computed(()=>queue.value[0] || null)
let cursor=0, generation=0, closed=false, touch=null
const fields=['input','output','label_origin','group_key','human_verdict','review_state','human_reviewed_at']
function expected(row){return Object.fromEntries(fields.map(key=>[key,row[key]]))}
async function loadMore(){
 if(loading.value || exhausted.value || closed)return
 const request=++generation, selected=filter.value, after=cursor;loading.value=true;error.value=''
 try{const result=await props.api(`/projects/${props.projectId}/examples/review?filter=${selected}&after=${after}`);if(closed || request!==generation)return;counts.value=result.counts;queue.value.push(...result.examples);if(result.examples.length)cursor=result.examples[result.examples.length-1].id;if(result.examples.length<20)exhausted.value=true}
 catch(e){if(!closed && request===generation)error.value=e.message}
 finally{if(!closed && request===generation)loading.value=false}
}
function reset(){generation++;cursor=0;queue.value=[];exhausted.value=false;loading.value=false;last.value=null;error.value='';void loadMore()}
watch(filter,reset)
function countChange(before,after){const old=before || 'pending',next=after || 'pending';if(old!==next){counts.value={...counts.value,[old]:Math.max(0,counts.value[old]-1),[next]:counts.value[next]+1}}}
async function decide(verdict){
 const item=current.value;if(!item || busy.value)return
 busy.value=true;error.value=''
 try{const result=await props.api(`/projects/${props.projectId}/examples/review/${item.id}`,{method:'PUT',body:JSON.stringify({verdict,expected:expected(item)})});if(closed)return;countChange(item.human_verdict,result.human_verdict);last.value={before:item,after:result};queue.value.shift();emit('changed');if(queue.value.length<4)void loadMore()}
 catch(e){if(!closed)error.value=`Review not saved: ${e.message}`}
 finally{if(!closed)busy.value=false}
}
async function undo(){
 if(!last.value || busy.value)return
 const {before,after}=last.value;busy.value=true;error.value=''
 try{const result=await props.api(`/projects/${props.projectId}/examples/review/${after.id}`,{method:'PUT',body:JSON.stringify({verdict:before.human_verdict,restore_review_state:before.review_state,expected:expected(after)})});if(closed)return;countChange(after.human_verdict,result.human_verdict);queue.value=[result,...queue.value.filter(item=>item.id!==result.id)];last.value=null;emit('changed')}
 catch(e){if(!closed)error.value=`Could not undo: ${e.message}`}
 finally{if(!closed)busy.value=false}
}
function skip(){if(!current.value || busy.value)return;queue.value.shift();if(queue.value.length<4)void loadMore()}
function keydown(event){if(event.defaultPrevented || event.repeat || event.altKey || event.ctrlKey || event.metaKey || event.target?.closest?.('input, textarea, select, a, [contenteditable="true"]'))return;if(event.key==='ArrowRight'){event.preventDefault();void decide('approved')}else if(event.key==='ArrowLeft'){event.preventDefault();void decide('rejected')}}
function touchStart(event){if(event.touches.length!==1){touch=null;return}const t=event.touches[0];touch={x:t.clientX,y:t.clientY}}
function touchEnd(event){if(!touch || !event.changedTouches.length)return;const t=event.changedTouches[0], dx=t.clientX-touch.x, dy=t.clientY-touch.y;touch=null;if(Math.abs(dx)>=90 && Math.abs(dx)>Math.abs(dy)*1.5)void decide(dx>0?'approved':'rejected')}
onMounted(()=>{window.addEventListener('keydown',keydown);void loadMore()})
onBeforeUnmount(()=>{closed=true;generation++;window.removeEventListener('keydown',keydown)})
</script>
<template>
<StandardDialog title="Review examples" eyebrow="Human review" wide @close="emit('close')">
  <div class="review-feed">
    <div class="review-feed__top"><div><p class="text-sm font-semibold">Is this a good training example?</p><p class="mt-1 text-xs leading-relaxed text-[#aaa3b3]">Unreviewed examples remain eligible. Rejected examples are excluded from new dataset versions until approved.</p></div><label class="label review-feed__filter">Show<select v-model="filter" class="field" :disabled="busy"><option value="pending">Awaiting review · {{ counts.pending }}</option><option value="approved">Approved · {{ counts.approved }}</option><option value="rejected">Rejected · {{ counts.rejected }}</option><option value="all">All examples</option></select></label></div>
    <p v-if="error" role="alert" class="rounded-lg border border-[#794a4b] bg-[#302022] p-3 text-xs text-[#ffd8d2]">{{ error }} <button type="button" class="underline" @click="reset">Reload</button></p>
    <article v-if="current" class="review-card" @touchstart.passive="touchStart" @touchend.passive="touchEnd"><div class="review-card__heading"><span class="eyebrow">Example #{{ current.id }}</span><span class="review-card__status">{{ current.human_verdict==='approved' ? 'Approved' : current.human_verdict==='rejected' ? 'Rejected' : 'Awaiting review' }}</span></div><div class="review-card__fields"><section><p class="eyebrow">Input</p><div class="review-card__value"><FormattedValue :value="current.input"/></div></section><section><p class="eyebrow">Expected output</p><div class="review-card__value review-card__value--output"><FormattedValue :value="current.output"/></div></section></div><p class="review-card__hint">Swipe left to reject · swipe right to approve</p></article>
    <div v-else class="review-feed__empty"><template v-if="loading">Loading examples…</template><template v-else-if="error">Review could not be loaded.</template><template v-else>No more examples in this view. Skipped examples remain available when you restart.</template><button v-if="!loading && !error" type="button" class="btn-secondary mt-3" @click="reset">Restart review</button></div>
    <div class="review-feed__meta"><span>{{ counts.approved }} approved · {{ counts.rejected }} rejected · {{ counts.pending }} awaiting review</span><span class="review-feed__keyboard">← Reject · Approve →</span></div>
  </div>
  <template #actions><UiButton variant="secondary" :disabled="busy || !last" @click="undo"><ArrowUturnLeftIcon class="h-4 w-4"/> Undo</UiButton><UiButton variant="secondary" :disabled="busy || !current" @click="skip"><ArrowRightIcon class="h-4 w-4"/> Skip</UiButton><button type="button" class="btn-secondary review-action--reject" :disabled="busy || !current" @click="decide('rejected')"><HandThumbDownIcon class="h-4 w-4"/> Reject</button><UiButton variant="primary" :disabled="busy || !current" @click="decide('approved')"><HandThumbUpIcon class="h-4 w-4"/> Approve</UiButton></template>
</StandardDialog>
</template>
