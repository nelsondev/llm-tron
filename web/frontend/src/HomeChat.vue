<script setup>
import { ref, computed, watch, onUnmounted, nextTick } from 'vue'
import ChatValidator from './ChatValidator.vue'
import ChatMarkdown from './ChatMarkdown.vue'
import ChatHistory from './ChatHistory.vue'
import {copyText} from './copy-text.js'
import { ArrowUpIcon, ChatBubbleLeftRightIcon, AdjustmentsHorizontalIcon, CheckBadgeIcon, ClockIcon, StopIcon, ClipboardDocumentIcon, ArrowPathIcon } from '@heroicons/vue/24/outline'
const emit=defineEmits(['add-model','open-settings'])
const props=defineProps({liveSignal:{type:Number,default:0},projectId:{type:[String,Number],required:true},projectName:{type:String,default:''},defaultSystemPrompt:{type:String,default:''},initialRun:{type:[String,Number],default:''},initialModel:{type:[String,Number],default:''},initialConversation:{type:[String,Number],default:''},models:{type:Array,default:()=>[]},worker:{type:Object,default:()=>({})},api:{type:Function,required:true},confirmRemoval:Function})
const projectId=computed(()=>String(props.projectId)),modelId=ref(''),runId=ref(''),runs=ref([]),prompt=ref(''),system=ref(''),messages=ref([]),state=ref(''),error=ref('')
const systemEdited=ref(false),runsLoaded=ref(false),conversationId=ref(null),historyPanel=ref(null),historyOpen=ref(typeof window!=='undefined' && window.innerWidth>=1024),activeTask=ref(null),hasOlder=ref(false),olderBefore=ref(null),historyLoading=ref(false),copied=ref(null)
let prefillAttempt=0,filledRun='',restoreAttempted=false,lastRoutedConversation=null
function rememberConversation(id){try{const key=`llmtron.chat.last.${projectId.value}`;if(id)localStorage.setItem(key,String(id));else localStorage.removeItem(key)}catch{}}
watch([runsLoaded,()=>props.models,()=>props.initialConversation],([loaded,,requested])=>{if(!loaded || props.initialRun || props.initialModel)return;if(requested && /^\d+$/.test(String(requested)) && lastRoutedConversation!==String(requested)){lastRoutedConversation=String(requested);restoreAttempted=true;if(String(conversationId.value)!==String(requested))selectConversation(Number(requested));return}if(restoreAttempted)return;restoreAttempted=true;try{const id=localStorage.getItem(`llmtron.chat.last.${projectId.value}`);if(id && /^\d+$/.test(id))selectConversation(Number(id))}catch{}},{immediate:true})
watch(()=>props.defaultSystemPrompt,value=>{if(!systemEdited.value)system.value=value || ''},{immediate:true})
let timer, generation=0, pollInFlight=null, refreshPending=false
let taskSocket=null,taskSocketLive=false,taskReconnect=null,observedSequence=0
function closeTaskStream(){clearTimeout(taskReconnect);taskReconnect=null;taskSocketLive=false;observedSequence=0;if(taskSocket){taskSocket.onclose=null;taskSocket.close();taskSocket=null}}
function applyPartial(taskId,text,sequence,model,adapter){
 if(!Number.isInteger(sequence) || sequence<observedSequence || typeof text!=='string')return
 observedSequence=sequence
 if(!text)return
 const existing=messages.value.find(m=>m.taskId===taskId && m.role==='assistant')
 if(existing){existing.content=text;existing.partial=true;return}
 const selected=selectedModel.value
 messages.value.push({role:'assistant',content:text,model:model || selected?.model,revision:selected?.revision,adapter,taskId,turnId:messages.value.find(m=>m.role==='user' && m.taskId===taskId)?.turnId,regenerated:!!messages.value.find(m=>m.role==='user' && m.taskId===taskId)?.regenerated,partial:true})
}
function openTaskStream(taskId,current){
 if(current!==generation || activeTask.value!==taskId || taskSocket)return
 let socket
 try{socket=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/api/v1/projects/${projectId.value}/tasks/${taskId}/stream`)}catch{return}
 taskSocket=socket
 socket.onopen=()=>{if(taskSocket===socket)taskSocketLive=true}
 socket.onmessage=event=>{
  if(taskSocket!==socket || current!==generation || activeTask.value!==taskId)return
  let frame;try{frame=JSON.parse(event.data)}catch{return}
  if(frame.type!=='chat')return
  applyPartial(taskId,frame.output,frame.seq)
  if(['completed','failed','cancelled','interrupted'].includes(frame.state)){clearTimeout(timer);void pollTask(taskId,current)}
 }
 socket.onclose=()=>{if(taskSocket!==socket)return;taskSocket=null;taskSocketLive=false;if(current===generation && activeTask.value===taskId)taskReconnect=setTimeout(()=>{taskReconnect=null;openTaskStream(taskId,current)},1500)}
 socket.onerror=()=>socket.close()
}
const preloadState=ref('')
let preloadTimer=null,preloadTask=null,preloadGeneration=0
const presenceToken=requestKey(),presenceProject=projectId.value
let presenceOpen=true,presenceReady=Promise.resolve(false)
function updatePresence(active){return props.api(`/projects/${presenceProject}/chat/presence`,{method:'POST',keepalive:true,body:JSON.stringify({token:presenceToken,active})}).then(()=>true).catch(()=>false)}
function registerPresence(){if(presenceOpen)presenceReady=updatePresence(true);return presenceReady}
function leavePresence(){if(!presenceOpen)return;presenceOpen=false;void updatePresence(false);void presenceReady.then(()=>{if(!presenceOpen)void updatePresence(false)})}
function returnPresence(event){if(event.persisted){presenceOpen=true;registerPresence()}}
registerPresence()
const presenceTimer=setInterval(registerPresence,20000)
window.addEventListener('pagehide',leavePresence)
window.addEventListener('pageshow',returnPresence)
async function cancelPreload(id,project){if(!id)return;try{await props.api(`/projects/${project}/tasks/${id}/cancel`,{method:'POST',body:'{}'})}catch{}}
watch([modelId,runId,runsLoaded,()=>props.worker.state,()=>props.worker.details?.capabilities?.includes('resident_chat_v1')],([model,adapter,loaded,worker,capable])=>{
 const attempt=++preloadGeneration,project=projectId.value,old=preloadTask;preloadTask=null;preloadState.value='';clearTimeout(preloadTimer)
 if(old)void cancelPreload(old,project)
 if(!model || !loaded || worker!=='online' || !capable)return
 preloadTimer=setTimeout(async()=>{
  if(attempt!==preloadGeneration || state.value)return
  try{
   const managed=await presenceReady;if(attempt!==preloadGeneration || !presenceOpen)return
   const task=await props.api(`/projects/${project}/tasks`,{method:'POST',body:JSON.stringify({kind:'chat_load',model_id:Number(model),run_id:adapter?Number(adapter):null,presence_managed:managed})})
   if(attempt!==preloadGeneration){void cancelPreload(task.id,project);return}
   preloadTask=task.id;preloadState.value='Preparing model…'
   const poll=async()=>{
    if(attempt!==preloadGeneration)return
    try{
     const item=await props.api(`/projects/${project}/tasks/${task.id}`)
     if(attempt!==preloadGeneration)return
     if(['completed','failed','cancelled','interrupted'].includes(item.state)){
      preloadTask=null;preloadState.value=''
      void props.api(`/projects/${project}/tasks/${task.id}`,{method:'DELETE'}).catch(()=>{})
     }else preloadTimer=setTimeout(poll,1000)
    }catch{if(attempt===preloadGeneration){preloadTask=null;preloadState.value=''}}
   }
   void poll()
  }catch{if(attempt===preloadGeneration)preloadState.value=''}
 },600)
},{immediate:true})
const conversation=ref(null), composer=ref(null), followConversation=ref(true)
function trackScroll(){const el=conversation.value;if(el)followConversation.value=el.scrollHeight-el.scrollTop-el.clientHeight<100}
watch([messages,state],()=>nextTick(()=>{if(conversation.value && followConversation.value)conversation.value.scrollTop=conversation.value.scrollHeight}),{deep:true})
function resizeComposer(){
 const el=composer.value;if(!el)return
 // Measure a hidden copy so the visible field can animate in both directions.
 const copy=el.cloneNode();const width=el.getBoundingClientRect().width
 Object.assign(copy.style,{position:'fixed',visibility:'hidden',pointerEvents:'none',height:'auto',minHeight:'0',maxHeight:'none',width:`${width}px`,left:'-9999px',top:'0',transition:'none'})
 copy.value=el.value;el.parentElement.appendChild(copy)
 const height=Math.max(36,Math.min(copy.scrollHeight,160));copy.remove();el.style.height=`${height}px`
}
function composerKeydown(event){if(event.key==='Enter' && !event.shiftKey && !event.ctrlKey && !event.altKey && !event.metaKey && !event.isComposing){event.preventDefault();send()}}

const isDemo=ref(false), validatingIndex=ref(null), automaticValidation=ref(false), automaticCheck=ref(false), pendingValidation=ref(null)
function toggleValidation(){automaticValidation.value=!automaticValidation.value;if(!automaticValidation.value){pendingValidation.value=null;if(automaticCheck.value){validatingIndex.value=null;automaticCheck.value=false}}}
function closeValidation(){validatingIndex.value=null;automaticCheck.value=false;if(pendingValidation.value!==null && automaticValidation.value){validatingIndex.value=pendingValidation.value;pendingValidation.value=null;automaticCheck.value=true}}
function saveValidation(value){if(validatingIndex.value!==null && messages.value[validatingIndex.value])messages.value[validatingIndex.value].validation=value}
const supported=computed(()=>props.worker?.state==='online' && props.worker?.details?.capabilities?.includes('chat_messages_v1'))
const selectedModel=computed(()=>props.models.find(m=>String(m.id)===String(modelId.value)))
const availableRuns=computed(()=>runs.value.filter(r=>r.base_model===selectedModel.value?.model))
const latestAssistant=computed(()=>{for(let i=messages.value.length-1;i>=0;i--)if(messages.value[i].role==='assistant' && !messages.value[i].partial)return i;return -1})
watch(projectId,async id=>{runs.value=[];runsLoaded.value=false;runId.value='';messages.value=[];isDemo.value=false;if(id)try{const result=await props.api(`/projects/${id}/runs?choices=adapters`);if(projectId.value===id){runs.value=result.runs;runsLoaded.value=true}}catch(e){if(projectId.value===id){error.value=e.message;runsLoaded.value=true}}},{immediate:true})
watch([()=>props.initialRun,()=>props.models,runsLoaded],async ([requested,models,loaded])=>{
 const id=String(requested || '');if(!id || !loaded || filledRun===id)return
 const attempt=++prefillAttempt,available=runs.value.find(run=>String(run.id)===id)
 if(!available){error.value='This run has no available completed adapter.';filledRun=id;return}
 try{
  const detail=await props.api(`/projects/${projectId.value}/runs/${id}`);if(attempt!==prefillAttempt || String(props.initialRun || '')!==id)return
  let config=detail.run.config || {};if(typeof config==='string')try{config=JSON.parse(config)}catch{config={}}
  const revision=config.model_revision,model=models.find(m=>m.status==='verified' && m.model===available.base_model && m.revision===revision)
  if(!model){error.value='Register and verify the exact base model revision used by this adapter, then select it to chat.';return}
  modelId.value=String(model.id);await nextTick();if(attempt!==prefillAttempt)return;runId.value=id;filledRun=id;error.value=''
 }catch(e){if(attempt===prefillAttempt)error.value=e.message}
},{immediate:true})
let filledModel=''
watch([()=>props.initialModel,()=>props.models,runsLoaded],([requested,models,loaded])=>{const id=String(requested || '');if(!id || !loaded || props.initialRun || filledModel===id)return;const model=models.find(item=>String(item.id)===id && item.status==='verified');if(!model){error.value='This model is not available for chat.';return}modelId.value=id;filledModel=id;error.value=''}, {immediate:true})
watch(modelId,()=>{runId.value=''})
function requestKey(){const bytes=new Uint8Array(16);crypto.getRandomValues(bytes);return Array.from(bytes,x=>x.toString(16).padStart(2,'0')).join('')}
function turnMessages(turn){const status=turn.current_state || turn.state, user={role:'user',content:turn.input,taskId:turn.task_id,turnId:turn.id,regenerated:!!turn.regenerate_of};const result=[user];if(typeof turn.output==='string' && (turn.output || status==='completed'))result.push({role:'assistant',content:turn.output,model:turn.model,revision:turn.revision,adapter:turn.adapter_name,taskId:turn.task_id,turnId:turn.id,regenerated:!!turn.regenerate_of,partial:status!=='completed'});if(status==='completed' && turn.output==null)result.push({role:'notice',content:'The completed response is unavailable.',taskId:turn.task_id});if(['failed','interrupted','cancelled'].includes(status))result.push({role:'notice',content:turn.current_error || `Response ${status}.`,taskId:turn.task_id});return result}
async function selectConversation(id){
 const current=++generation;closeTaskStream();clearTimeout(timer);historyLoading.value=true;state.value='';activeTask.value=null;validatingIndex.value=null;pendingValidation.value=null;isDemo.value=false;error.value='';conversationId.value=id;rememberConversation(id)
 try{const data=await props.api(`/projects/${projectId.value}/conversations/${id}`);if(current!==generation)return
  system.value=data.conversation.system_prompt || '';systemEdited.value=true;messages.value=data.turns.flatMap(turnMessages);hasOlder.value=data.has_more;olderBefore.value=data.next_before;followConversation.value=true
  const last=data.turns.at(-1);if(last){const model=props.models.find(m=>m.status==='verified' && m.model===last.model && m.revision===last.revision);modelId.value=model?String(model.id):'';await nextTick();runId.value=last.adapter_run_id && runs.value.some(r=>r.id===last.adapter_run_id)?String(last.adapter_run_id):'';if(!model)error.value='The model revision used in this conversation is unavailable. Choose a verified model to continue.';else if(last.adapter_run_id && !runId.value)error.value='The adapter used in this conversation is unavailable. Choose an available adapter or the base model to continue.';if(['queued','running','cancelling'].includes(last.current_state) && last.task_id){activeTask.value=last.task_id;state.value=last.current_state;pollTask(last.task_id,current)}}
 }catch(e){if(current===generation)error.value=e.message}finally{if(current===generation)historyLoading.value=false}
 if(window.innerWidth<1024)historyOpen.value=false
}
async function loadOlder(){if(!conversationId.value || !olderBefore.value || historyLoading.value)return;const id=conversationId.value,current=generation;historyLoading.value=true;try{const data=await props.api(`/projects/${projectId.value}/conversations/${id}?before=${olderBefore.value}`);if(current!==generation)return;followConversation.value=false;const el=conversation.value,old=el?.scrollHeight || 0;messages.value=[...data.turns.flatMap(turnMessages),...messages.value];hasOlder.value=data.has_more;olderBefore.value=data.next_before;await nextTick();if(el)el.scrollTop=el.scrollHeight-old}catch(e){if(current===generation)error.value=e.message}finally{if(current===generation)historyLoading.value=false}}
async function pollTask(taskId,current){
 if(!taskId || current!==generation || String(activeTask.value)!==String(taskId))return
 if(!taskSocket && !taskReconnect)openTaskStream(taskId,current)
 if(pollInFlight?.generation===current && pollInFlight.taskId===taskId){refreshPending=true;return}
 const marker={generation:current,taskId};pollInFlight=marker;refreshPending=false
 try{const item=await props.api(`/projects/${projectId.value}/tasks/${taskId}`);if(current!==generation)return;error.value='';state.value=item.state
  if(item.state!=='completed')applyPartial(taskId,item.partial_output,item.stream_seq,item.model,item.adapter_name)
  if(item.state==='completed'){closeTaskStream();const result=typeof item.result==='string'?JSON.parse(item.result):item.result;if(!result || typeof result.output!=='string'){state.value='';activeTask.value=null;error.value='The worker returned no response.';return}const saved=messages.value.find(m=>m.taskId===taskId && m.role==='assistant');if(saved){saved.content=result.output;saved.partial=false}else{const selected=selectedModel.value;messages.value.push({role:'assistant',content:result.output,model:item.model || selected?.model,revision:selected?.revision,adapter:item.adapter_name,taskId,turnId:messages.value.find(m=>m.role==='user' && m.taskId===taskId)?.turnId,regenerated:!!messages.value.find(m=>m.role==='user' && m.taskId===taskId)?.regenerated})}state.value='';activeTask.value=null;historyPanel.value?.refresh();if(automaticValidation.value){const index=messages.value.findIndex(m=>m.role==='assistant' && m.taskId===taskId);if(index>=0){if(validatingIndex.value!==null)pendingValidation.value=index;else{automaticCheck.value=true;validatingIndex.value=index}}}}
  else if(['failed','cancelled','interrupted'].includes(item.state)){closeTaskStream();messages.value.push({role:'notice',content:item.error || `Response ${item.state}.`,taskId});state.value='';activeTask.value=null;historyPanel.value?.refresh()}
  else timer=setTimeout(()=>pollTask(taskId,current),2000)
 }catch(e){if(current===generation){if(e.message==='Task not found'){state.value='';activeTask.value=null;error.value='This request is no longer available.'}else{error.value='Connection interrupted. Reconnecting to the existing request…';state.value='reconnecting';timer=setTimeout(()=>pollTask(taskId,current),4000)}}}
 finally{if(pollInFlight===marker){pollInFlight=null;if(refreshPending && current===generation && activeTask.value===taskId && state.value!=='reconnecting'){refreshPending=false;clearTimeout(timer);timer=setTimeout(()=>pollTask(taskId,current),100)}}}
}
watch(()=>props.liveSignal,()=>{if(!activeTask.value || state.value==='reconnecting' || taskSocketLive)return;const taskId=activeTask.value,current=generation;clearTimeout(timer);timer=setTimeout(()=>pollTask(taskId,current),100)})
async function stopResponse(){if(!activeTask.value || state.value==='cancelling')return;try{await props.api(`/projects/${projectId.value}/tasks/${activeTask.value}/cancel`,{method:'POST',body:'{}'});state.value='cancelling'}catch(e){error.value=e.message}}
function send(){return submitMessage(prompt.value.trim())}
async function submitMessage(text,regenerateTurnId=null){
 if(isDemo.value)clear();if(!text || !projectId.value || !modelId.value || !supported.value || state.value || historyLoading.value)return
 const current=++generation,key=requestKey();closeTaskStream();error.value='';state.value='submitting';if(!regenerateTurnId)prompt.value='';followConversation.value=true;messages.value.push({role:'user',content:text,regenerated:!!regenerateTurnId});nextTick(resizeComposer)
 try{
  if(!conversationId.value){const created=await props.api(`/projects/${projectId.value}/conversations`,{method:'POST',body:JSON.stringify({system_prompt:system.value})});if(current!==generation)return;conversationId.value=created.id;rememberConversation(created.id);historyPanel.value?.refresh()}
  const managed=await presenceReady;if(current!==generation)return
  const cid=conversationId.value;const body={kind:'playground',model_id:Number(modelId.value),run_id:runId.value?Number(runId.value):null,input:text,system_prompt:system.value,conversation_id:cid,request_key:key,presence_managed:managed,...(regenerateTurnId ? {regenerate_turn_id:regenerateTurnId} : {})}
  async function submit(){try{const task=await props.api(`/projects/${projectId.value}/tasks`,{method:'POST',body:JSON.stringify(body)});if(current!==generation)return;activeTask.value=task.id;messages.value.at(-1).taskId=task.id;messages.value.at(-1).turnId=task.turn_id;historyPanel.value?.refresh();await pollTask(task.id,current)}catch(e){if(current!==generation)return;try{const data=await props.api(`/projects/${projectId.value}/conversations/${cid}?request_key=${key}`);if(current!==generation)return;const found=data.turns.find(t=>t.request_key===key);if(found?.task_id){activeTask.value=found.task_id;messages.value.at(-1).taskId=found.task_id;messages.value.at(-1).turnId=found.id;await pollTask(found.task_id,current)}else{messages.value.pop();if(!regenerateTurnId)prompt.value=text;state.value='';error.value=e.message;nextTick(resizeComposer)}}catch{if(current===generation){state.value='reconnecting';error.value='Connection interrupted. Checking whether the message was queued…';timer=setTimeout(submit,4000)}}}}
  await submit()
 }catch(e){if(current===generation){messages.value.pop();if(!regenerateTurnId)prompt.value=text;state.value='';error.value=e.message;nextTick(resizeComposer)}}
}
function regenerate(message){if(!message.turnId || state.value)return;const previous=messages.value.find(m=>m.role==='user' && m.turnId===message.turnId);if(previous)submitMessage(previous.content,message.turnId)}
async function copyResponse(text,index){try{await copyText(text);copied.value=index;setTimeout(()=>{if(copied.value===index)copied.value=null},1800)}catch{error.value='Could not copy this response.'}}
function clear(){generation++;closeTaskStream();clearTimeout(timer);validatingIndex.value=null;pendingValidation.value=null;automaticCheck.value=false;conversationId.value=null;rememberConversation(null);activeTask.value=null;hasOlder.value=false;olderBefore.value=null;messages.value=[];error.value='';state.value='';isDemo.value=false;followConversation.value=true;system.value=props.defaultSystemPrompt || '';systemEdited.value=false}
function removedConversation(id){if(String(conversationId.value)===String(id))clear()}
function newConversation(){clear();if(window.innerWidth<1024)historyOpen.value=false}

function showDemo(){clear();isDemo.value=true;messages.value=[{role:'user',content:'What can I do with a fine-tuned model?'},{role:'assistant',content:'You can teach a model to respond in a preferred format or style, then compare its answers with the original model.'}];if(automaticValidation.value){automaticCheck.value=true;validatingIndex.value=1}}
onUnmounted(()=>{leavePresence();clearInterval(presenceTimer);window.removeEventListener('pagehide',leavePresence);window.removeEventListener('pageshow',returnPresence);generation++;closeTaskStream();prefillAttempt++;preloadGeneration++;clearTimeout(timer);clearTimeout(preloadTimer);if(preloadTask)void cancelPreload(preloadTask,projectId.value)})
</script>
<template>
<section class="home-chat" data-tour="chat">
 <Teleport to="#chat-toolbar"><div class="chat-model-bar">
  <div class="chat-model-bar__selectors">
   <span data-tour="chat-project" class="chat-project-context" :title="projectName">{{ projectName }}</span>
   <span class="chat-model-bar__divider" aria-hidden="true"/>
   <label data-tour="chat-model" class="chat-select chat-select--model"><span class="sr-only">Model</span><select v-model="modelId" aria-label="Model" :disabled="!!state"><option value="">Choose a model</option><option v-for="m in models.filter(m=>m.status==='verified')" :key="m.id" :value="String(m.id)">{{ m.model }}</option></select></label>
   <label data-tour="chat-adapter" class="chat-select"><span class="sr-only">Adapter</span><select v-model="runId" aria-label="Adapter" :disabled="!!state || !modelId"><option value="">Base model</option><option v-for="r in availableRuns" :key="r.id" :value="String(r.id)">{{ r.name }}</option></select></label>
  </div>
  <button type="button" class="chat-history-toggle" :aria-expanded="historyOpen" aria-label="Toggle conversations" title="Conversations" @click="historyOpen=!historyOpen"><ClockIcon/></button>
 </div></Teleport>
 <div class="chat-layout">
 <div class="chat-stage">
 <details class="chat-instructions"><summary><AdjustmentsHorizontalIcon/> <span>Instructions</span></summary><label class="sr-only" for="chat-system-prompt">System prompt</label><textarea id="chat-system-prompt" v-model="system" class="field" rows="3" @input="systemEdited=true" :disabled="!!state" placeholder="Give the model instructions for this conversation…"/></details>
 <div ref="conversation" class="home-chat__conversation" aria-live="polite" @scroll.passive="trackScroll">
  <div v-if="historyLoading && !messages.length" class="chat-history-loading" role="status">Loading conversation…</div><div v-else-if="!messages.length" class="home-chat__empty"><div class="chat-welcome-icon"><ChatBubbleLeftRightIcon/></div><strong>What would you like to explore?</strong><span>Chat with a base model or try an adapter you’ve trained.</span><button v-if="!supported" type="button" class="home-chat__demo-link" @click="showDemo">See an example conversation <span aria-hidden="true">→</span></button></div>
  <button v-if="hasOlder" type="button" class="chat-load-older" :disabled="historyLoading || validatingIndex!==null" @click="loadOlder">{{ historyLoading ? 'Loading…' : 'Load earlier messages' }}</button>
  <div v-for="(message,i) in messages" :key="i" class="chat-turn" :class="`chat-turn--${message.role}`"><div class="chat-turn__label">{{ message.role==='user' ? 'You' : message.role==='notice' ? 'Request' : (message.model || selectedModel?.model || 'Assistant') }}<span v-if="message.role==='assistant' && message.regenerated" class="chat-turn__provenance"> · Regenerated</span><span v-if="message.role==='assistant' && message.partial && !state" class="chat-turn__provenance"> · Partial response</span><span v-if="message.role==='assistant' && message.revision" class="chat-turn__provenance"> · {{ message.revision.slice(0,8) }}<template v-if="message.adapter"> · {{ message.adapter }}</template></span></div><div class="home-chat__message" :class="`home-chat__message--${message.role}`"><ChatMarkdown v-if="message.role==='assistant'" :value="message.content" :streaming="!!message.partial" @progress="nextTick(()=>{if(conversation && followConversation)conversation.scrollTop=conversation.scrollHeight})"/><p v-else>{{ message.content }}</p></div><div v-if="message.role==='assistant'" class="chat-turn__actions"><button type="button" class="chat-copy" :aria-label="copied===i ? 'Copied' : 'Copy response'" :title="copied===i ? 'Copied' : 'Copy response'" @click="copyResponse(message.content,i)"><ClipboardDocumentIcon/> {{ copied===i ? 'Copied' : 'Copy' }}</button><button v-if="message.role==='assistant' && i===latestAssistant && message.turnId && !state" type="button" class="chat-copy" title="Regenerate this response" @click="regenerate(message)"><ArrowPathIcon/> Regenerate</button><span v-if="message.role==='assistant' && (message.validation || (validatingIndex===i && automaticCheck))" class="chat-validation-indicator" :class="message.validation ? `chat-validation-indicator--${message.validation.status}` : ''" role="status"><CheckBadgeIcon/> {{ message.validation ? ({pass:'Passed',fail:'Failed',error:'Error',skipped:'Skipped',metric:'Measured'}[message.validation.status] || 'Validation complete') : 'Validating…' }}<template v-if="message.validation?.value != null"> · {{ message.validation.value }}</template></span></div></div>
  <div v-if="preloadState && !state" class="chat-thinking" role="status"><span class="chat-thinking__dot"/><span>Preparing model…</span></div>
  <div v-if="state" class="chat-thinking"><span class="chat-thinking__dot"/><span>{{ state==='queued' ? 'Waiting for the worker…' : state==='cancelling' ? 'Stopping…' : state==='reconnecting' ? 'Reconnecting to the request…' : state==='submitting' ? 'Sending…' : 'Generating a response…' }}</span></div>
 </div>
 <div class="chat-bottom">
  <p v-if="isDemo" class="home-chat__demo-note">Example conversation · No model or worker was used. <button type="button" @click="clear">Clear example</button></p><p v-if="error" class="home-chat__error" role="alert">{{ error }}</p>
  <form class="home-chat__composer" @submit.prevent="send"><textarea ref="composer" v-model="prompt" rows="1" maxlength="50000" placeholder="Message your model…" aria-label="Message your model" :disabled="!!state" @input="resizeComposer" @keydown="composerKeydown"/><button type="button" class="chat-validator-toggle" :class="{'chat-validator-toggle--active':automaticValidation}" :aria-pressed="automaticValidation" :aria-label="automaticValidation ? 'Automatic validation on' : 'Automatic validation off'" :title="automaticValidation ? 'Automatic validation on · click to turn off' : 'Automatically validate new responses'" @click="toggleValidation"><CheckBadgeIcon/></button><button v-if="activeTask && state!=='cancelling'" type="button" class="chat-stop" title="Stop response" aria-label="Stop response" @click="stopResponse"><StopIcon/></button><button type="submit" class="home-chat__send" title="Send message" aria-label="Send message" :disabled="!supported || !projectId || !modelId || !prompt.trim() || !!state"><ArrowUpIcon/></button></form><p class="chat-compose-hint">Enter to send <span aria-hidden="true">·</span> Shift + Enter for a new line</p>
  <p class="chat-connection"><span class="chat-connection__dot" :class="{'chat-connection__dot--online':supported}"/><template v-if="worker?.state!=='online'">Worker offline · <button type="button" class="chat-connection__link" @click="emit('open-settings')">Connect worker</button></template><template v-else-if="!supported">Update the worker to enable chat</template><template v-else-if="!models.some(m=>m.status==='verified')">No verified model · <button type="button" class="chat-connection__link" @click="emit('add-model')">Add model</button></template><template v-else-if="!modelId">Choose a model in the toolbar to begin</template><template v-else>Connected to worker · Conversations are saved in this project</template></p>
 </div>
 </div>
  <button v-if="historyOpen" type="button" class="chat-history-backdrop" aria-label="Close conversations" @click="historyOpen=false"/>
  <Transition name="chat-panel"><ChatHistory v-if="historyOpen" ref="historyPanel" :project-id="projectId" :selected="conversationId" :api="api" :confirm-removal="confirmRemoval" @select="selectConversation" @new="newConversation" @close="historyOpen=false" @removed="removedConversation" @error="error=$event"/></Transition>
</div>
 <ChatValidator v-if="validatingIndex!==null && messages[validatingIndex]" :key="`${validatingIndex}-${automaticCheck}`" :project-id="projectId" :input="messages[validatingIndex-1]?.content || ''" :output="messages[validatingIndex].content" :api="api" :automatic="automaticCheck" @finished="saveValidation" @close="closeValidation"/>
</section>
</template>
