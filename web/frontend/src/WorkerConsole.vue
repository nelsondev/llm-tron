<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { workerOutput } from './worker-output.js'
const props=defineProps({worker:{type:Object,default:()=>({})},progress:{type:Object,default:null},compact:Boolean})
const viewport=ref(null),follow=ref(true)
const active=computed(()=>props.worker.state==='online' && !!props.worker.activity)
const activity=computed(()=>active.value ? props.worker.activity : null)
const isStopping=computed(()=>activity.value?.status==='cancelling' || activity.value?.state==='cancelling')
const taskName=computed(()=>activity.value ? `${activity.value.project_name || 'Workspace'} · ${activity.value.type==='training' ? activity.value.name : activity.value.kind}` : '')
const lines=computed(()=>workerOutput(props.worker))
const lineKey=computed(()=>`${activity.value?.type || ''}:${activity.value?.id || ''}`)
watch(lineKey,()=>{follow.value=true})
watch(()=>[lineKey.value,taskName.value,props.progress?.label,props.progress?.percent,...lines.value],async()=>{await nextTick();if(follow.value && viewport.value)viewport.value.scrollTop=viewport.value.scrollHeight},{flush:'post',immediate:true})
function onScroll(){const el=viewport.value;if(el)follow.value=el.scrollHeight-el.scrollTop-el.clientHeight<18}
async function resume(){follow.value=true;await nextTick();if(viewport.value)viewport.value.scrollTop=viewport.value.scrollHeight}
</script>
<template><div class="worker-console"><span class="worker-status-dot" :class="{'worker-status-dot--online':worker.state==='online'}" role="img" :aria-label="worker.state==='online'?'Worker online':'Worker offline'" :title="worker.state==='online'?'Worker online':'Worker offline'"></span><div class="worker-console__title"><span>WORKER // {{ active && activity?.type==='training' ? 'RECENT OUTPUT' : active ? 'TASK PROGRESS' : 'TERMINAL' }}</span><button v-if="active && lines.length && !follow" type="button" class="text-[#c0ffdb] hover:text-white" @click="resume">Follow ↓</button><span v-else-if="active && lines.length" class="text-[#83768d]">FOLLOWING</span></div><div ref="viewport" class="worker-console__screen" :class="compact ? 'h-24' : 'h-36'" role="log" aria-live="off" aria-label="Recent worker output" @scroll="onScroll"><div class="break-words text-[#a99db3]"><span class="mr-1 text-[#7ab091]" aria-hidden="true">›</span>{{ active ? `${isStopping ? 'Stopping' : 'Working'}: ${taskName}` : worker.state==='online' ? 'Worker online · ready for work' : 'Worker offline · waiting for connection' }}</div><div v-if="active && progress" class="break-words text-[#c7b5df]"><span class="mr-1 text-[#7ab091]" aria-hidden="true">›</span>{{ progress.label }} · {{ progress.percent }}%</div><template v-if="lines.length"><div v-for="(line,index) in lines" :key="index" class="whitespace-pre-wrap break-words"><span class="mr-1 text-[#7ab091]" aria-hidden="true">›</span>{{ line }}</div></template><div v-else-if="active" class="text-[#8e8299]"><span class="mr-1 text-[#7ab091]" aria-hidden="true">›</span>{{ activity?.type==='training' ? 'Waiting for training output…' : 'This task does not report live log output.' }}</div></div><p v-if="active && activity?.type!=='training' && lines.length" class="mt-1 text-[10px] text-[#92869d]">Reported progress; live task logs are unavailable.</p></div></template>
