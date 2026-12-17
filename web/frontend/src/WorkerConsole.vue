<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { workerOutput, workerTerminalStats } from './worker-output.js'
import { CheckCircleIcon, XCircleIcon, PauseCircleIcon, PlayCircleIcon } from '@heroicons/vue/24/outline'
const props=defineProps({worker:{type:Object,default:()=>({})},progress:{type:Object,default:null},compact:Boolean,queueBusy:Boolean})
const emit=defineEmits(['toggle-queue'])
const viewport=ref(null),follow=ref(true)
const active=computed(()=>props.worker.state==='online' && !!props.worker.activity)
const activity=computed(()=>active.value ? props.worker.activity : null)
const isStopping=computed(()=>activity.value?.status==='cancelling' || activity.value?.state==='cancelling')
const taskName=computed(()=>activity.value ? `${activity.value.project_name || 'Workspace'} · ${activity.value.type==='training' ? activity.value.name : activity.value.kind}` : '')
const statusText=computed(()=>active.value ? `${props.worker.queue_paused ? 'Queue paused after current job · ' : ''}${isStopping.value ? 'Stopping' : 'Working'} · ${taskName.value}` : props.worker.state!=='online' ? `Worker offline${props.worker.queue_paused ? ' · queue paused' : ''}` : props.worker.queue_paused ? 'Queue paused' : 'Ready for work')
const stats=computed(()=>workerTerminalStats(props.worker))
const lines=computed(()=>props.compact ? [] : workerOutput(props.worker))
const lineKey=computed(()=>`${activity.value?.type || ''}:${activity.value?.id || ''}`)
watch(lineKey,()=>{follow.value=true})
watch(()=>[lineKey.value,taskName.value,props.progress?.label,props.progress?.percent,...lines.value],async()=>{await nextTick();if(follow.value && viewport.value)viewport.value.scrollTop=viewport.value.scrollHeight},{flush:'post',immediate:true})
function onScroll(){const el=viewport.value;if(el)follow.value=el.scrollHeight-el.scrollTop-el.clientHeight<18}
async function resume(){follow.value=true;await nextTick();if(viewport.value)viewport.value.scrollTop=viewport.value.scrollHeight}
</script>
<template>
  <div class="worker-console">
    <div class="worker-console__title"><span>WORKER // {{ compact ? 'PROGRESS' : active && activity?.type==='training' ? 'OUTPUT' : active ? 'TASK PROGRESS' : 'TERMINAL' }}</span><div class="worker-console__header-actions"><button v-if="!compact && active && lines.length && !follow" type="button" class="text-[#c0ffdb] hover:text-white" @click="resume">Follow ↓</button><span v-else-if="!compact && active && lines.length" class="text-[#83768d]">FOLLOWING</span><button v-if="compact" type="button" class="worker-console__icon worker-console__queue" :class="{'worker-console__queue--paused':worker.queue_paused}" :disabled="queueBusy" :aria-label="worker.queue_paused ? 'Resume queue' : 'Pause queue after current job'" :title="worker.queue_paused ? 'Resume queue' : 'Pause queue after current job'" @click="emit('toggle-queue')"><component :is="worker.queue_paused ? PlayCircleIcon : PauseCircleIcon" aria-hidden="true"/></button><span class="worker-console__icon worker-console__connection" :class="{'worker-console__connection--online':worker.state==='online'}" role="img" :aria-label="worker.state==='online'?'Worker online':'Worker offline'" :title="worker.state==='online'?'Worker online':'Worker offline'"><component :is="worker.state==='online' ? CheckCircleIcon : XCircleIcon" aria-hidden="true"/></span></div></div>
    <template v-if="compact">
      <p class="worker-progress__status" :title="statusText">{{ statusText }}</p>
      <div v-if="worker.state==='online'" class="worker-console__meters" aria-label="Worker progress and GPU memory">
        <div v-if="stats.group" class="worker-meter"><div class="worker-meter__heading"><span>TUNA</span><span>{{ stats.group.completed }} / {{ stats.group.total }} · {{ stats.group.percent }}%</span></div><div class="worker-meter__track" role="progressbar" aria-label="Optuna trials finished" aria-valuemin="0" aria-valuemax="100" :aria-valuenow="stats.group.percent" :aria-valuetext="`${stats.group.completed} of ${stats.group.total} finished`"><div class="worker-meter__fill worker-meter__fill--group" :style="{width:`${stats.group.percent}%`}"></div></div></div>
        <div v-if="activity?.type==='training'" class="worker-meter"><div class="worker-meter__heading"><span>STEP</span><span>{{ stats.steps ? `${stats.steps.current.toLocaleString()} / ${stats.steps.total.toLocaleString()} · ${stats.steps.percent}%` : 'Unavailable' }}</span></div><div class="worker-meter__track" role="progressbar" aria-label="Training steps" aria-valuemin="0" aria-valuemax="100" :aria-valuenow="stats.steps?.percent" :aria-valuetext="stats.steps ? `${stats.steps.current} of ${stats.steps.total} steps` : 'Unavailable'"><div class="worker-meter__fill worker-meter__fill--steps" :style="{width:`${stats.steps?.percent ?? 0}%`}"></div></div></div>
        <div v-else-if="active && progress" class="worker-meter"><div class="worker-meter__heading"><span>TASK</span><span>{{ progress.percent }}%</span></div><div class="worker-meter__track" role="progressbar" :aria-label="progress.label" aria-valuemin="0" aria-valuemax="100" :aria-valuenow="progress.percent"><div class="worker-meter__fill worker-meter__fill--steps" :style="{width:`${Math.max(0,Math.min(100,progress.percent))}%`}"></div></div></div>
        <div class="worker-meter"><div class="worker-meter__heading"><span>VMEM</span><span>{{ stats.vmem ? `${(stats.vmem.used/1024).toFixed(1)} / ${(stats.vmem.total/1024).toFixed(1)} GiB · ${stats.vmem.percent}%` : 'Unavailable' }}</span></div><div class="worker-meter__track" role="progressbar" aria-label="GPU device memory" aria-valuemin="0" aria-valuemax="100" :aria-valuenow="stats.vmem?.percent" :aria-valuetext="stats.vmem ? `${stats.vmem.used} of ${stats.vmem.total} MiB used` : 'Unavailable'"><div class="worker-meter__fill worker-meter__fill--memory" :style="{width:`${stats.vmem?.percent ?? 0}%`}"></div></div></div>
      </div>
    </template>
    <template v-else>
      <div ref="viewport" class="worker-console__screen h-36" role="log" aria-live="off" aria-label="Recent worker output" @scroll="onScroll"><div class="break-words text-[#a99db3]"><span class="mr-1 text-[#7ab091]" aria-hidden="true">›</span>{{ active ? `${isStopping ? 'Stopping' : 'Working'}: ${taskName}` : worker.state==='online' ? 'Worker online · ready for work' : 'Worker offline · waiting for connection' }}</div><div v-if="active && progress" class="break-words text-[#c7b5df]"><span class="mr-1 text-[#7ab091]" aria-hidden="true">›</span>{{ progress.label }} · {{ progress.percent }}%</div><template v-if="lines.length"><div v-for="(line,index) in lines" :key="index" class="whitespace-pre-wrap break-words"><span class="mr-1 text-[#7ab091]" aria-hidden="true">›</span>{{ line }}</div></template><div v-else-if="active" class="text-[#8e8299]"><span class="mr-1 text-[#7ab091]" aria-hidden="true">›</span>{{ activity?.type==='training' ? 'Waiting for training output…' : 'This task does not report live log output.' }}</div></div>
      <p v-if="active && activity?.type!=='training' && lines.length" class="mt-1 text-[10px] text-[#92869d]">Reported progress; live task logs are unavailable.</p>
    </template>
  </div>
</template>
