<script setup>
import {ref,onMounted,onUnmounted,watch,nextTick} from 'vue'
import ContextTarget from './ui/ContextTarget.vue'
import {PlusIcon, PencilSquareIcon, TrashIcon, XMarkIcon, CheckIcon, ChatBubbleLeftRightIcon} from '@heroicons/vue/24/outline'
const props=defineProps({projectId:{type:[String,Number],required:true},selected:[String,Number],api:{type:Function,required:true},confirmRemoval:Function})
const emit=defineEmits(['select','new','close','removed','error'])
const items=ref([]),page=ref(1),total=ref(0),loading=ref(false),editing=ref(null),name=ref(''),busy=ref(false),loadError=ref(''),historyRoot=ref(null)
let request=0,refreshTimer
async function load(){const current=++request;loading.value=true;try{const data=await props.api(`/projects/${props.projectId}/conversations?page=${page.value}&page_size=20`);if(current===request){loadError.value='';items.value=data.conversations;total.value=data.total;if(page.value>1 && !items.value.length)page.value--}}catch(e){if(current===request)loadError.value=e.message}finally{if(current===request)loading.value=false}}
watch(page,load);onMounted(()=>{load();refreshTimer=setInterval(()=>{if(!loading.value && items.value.some(item=>['queued','running','cancelling'].includes(item.latest_state)))load()},5000)});onUnmounted(()=>{request++;clearInterval(refreshTimer)});defineExpose({refresh:load})
async function edit(item){editing.value=item.id;name.value=item.title;await nextTick();historyRoot.value?.querySelector('.chat-history__edit input')?.focus()}
async function rename(item){const value=name.value.trim();if(!value || busy.value)return;busy.value=true;try{await props.api(`/projects/${props.projectId}/conversations/${item.id}`,{method:'PUT',body:JSON.stringify({title:value})});editing.value=null;await load()}catch(e){emit('error',e.message)}finally{busy.value=false}}
async function remove(item){if(!props.confirmRemoval || !await props.confirmRemoval(item.title,'This permanently deletes the conversation and its chat requests. Active requests must finish or be stopped first.'))return;busy.value=true;try{await props.api(`/projects/${props.projectId}/conversations/${item.id}`,{method:'DELETE'});emit('removed',item.id);await load()}catch(e){emit('error',e.message)}finally{busy.value=false}}
function chatMenuItems(){return [{id:'rename',label:'Rename',icon:PencilSquareIcon,disabled:busy.value},{id:'delete',label:'Delete',icon:TrashIcon,danger:true,disabled:busy.value}]}
function chatMenuAction(item,action){if(action==='rename')edit(item);else if(action==='delete')remove(item)}
function date(value){const d=new Date((value || '').replace(' ','T')+'Z');return Number.isNaN(d.getTime())?'':d.toLocaleDateString(undefined,{month:'short',day:'numeric'})}
</script>
<template>
<aside ref="historyRoot" class="chat-history" aria-label="Project conversations">
 <div class="chat-history__heading"><div><p class="chat-history__eyebrow">PROJECT CHAT</p><strong>Conversations</strong><span>Right-click or hold a conversation for actions</span></div><button class="chat-history__close" type="button" title="Close conversations" aria-label="Close conversations" @click="emit('close')"><XMarkIcon/></button></div>
 <button class="chat-history__new" type="button" @click="emit('new')"><PlusIcon/> New conversation</button>
 <div class="chat-history__list"><p v-if="loading && !items.length" class="chat-history__empty" role="status">Loading conversations…</p><div v-else-if="loadError && !items.length" class="chat-history__empty" role="alert"><p>Could not load conversations.</p><button type="button" class="chat-history__retry" @click="load">Try again</button></div><div v-else-if="!items.length" class="chat-history__empty chat-history__empty--welcome"><ChatBubbleLeftRightIcon/><strong>No conversations yet</strong><p>Start a conversation and it will appear here.</p></div><p v-if="loadError && items.length" class="chat-history__load-error" role="status">Couldn’t refresh. <button type="button" @click="load">Retry</button></p>
  <ContextTarget v-for="item in items" :key="item.id" class="chat-history__item" :menu-title="item.title" :menu-items="editing===item.id ? [] : chatMenuItems()" @context-action="chatMenuAction(item,$event)" :class="{'chat-history__item--active':String(selected)===String(item.id)}">
   <form v-if="editing===item.id" class="chat-history__edit" @submit.prevent="rename(item)" @keydown.esc.stop="editing=null"><input v-model="name" maxlength="120" aria-label="Conversation name" autofocus/><button type="submit" :disabled="busy || !name.trim()" aria-label="Save name"><CheckIcon/></button><button type="button" aria-label="Cancel rename" @click="editing=null"><XMarkIcon/></button></form>
   <template v-else><button type="button" class="chat-history__select" :aria-current="String(selected)===String(item.id) ? 'page' : undefined" @click="emit('select',item.id)"><ChatBubbleLeftRightIcon class="chat-history__item-icon"/><span class="chat-history__item-text"><strong>{{ item.title }}</strong><small><i v-if="['queued','running','cancelling'].includes(item.latest_state)" class="chat-history__activity"/>{{ ['queued','running','cancelling'].includes(item.latest_state) ? ({queued:'Waiting',running:'Generating',cancelling:'Stopping'}[item.latest_state]) : date(item.updated_at) }}</small></span></button></template>
  </ContextTarget>
 </div>
 <div v-if="total>20" class="chat-history__pagination"><button :disabled="page===1" @click="page--">Previous</button><span>{{ page }} / {{ Math.ceil(total/20) }}</span><button :disabled="page*20>=total" @click="page++">Next</button></div>
</aside>
</template>
