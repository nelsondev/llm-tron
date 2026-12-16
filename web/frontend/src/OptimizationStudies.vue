<script setup>
import { ref, watch, onMounted, onBeforeUnmount } from 'vue'
const props=defineProps({projectId:[String,Number], api:Function, refreshKey:Number, canTrain:Boolean, confirmRemoval:Function})
const emit=defineEmits(['view-run','error','count','changed'])
const studies=ref([]), busy=ref(null), expanded=ref(null)
let timer, generation=0
async function load(){ const id=props.projectId, token=++generation; if(!id){studies.value=[];return} try { const data=await props.api(`/projects/${id}/optimizations`); if(token===generation) { studies.value=data.studies; emit('count', data.studies.length) } } catch(e){ if(token===generation) emit('error',e.message) } }
async function action(group,what){ busy.value=group.study.id;try {await props.api(`/projects/${props.projectId}/optimizations/${group.study.id}/${what}`,{method:'POST',body:'{}'});await load()}catch(e){emit('error',e.message)}finally{busy.value=null} }
async function remove(group){ if(!await props.confirmRemoval(group.study.name,'This study will be removed. Its runs and artifacts will remain available.')) return; busy.value=group.study.id;try {await props.api(`/projects/${props.projectId}/optimizations/${group.study.id}`,{method:'DELETE'});await load();emit('changed')}catch(e){emit('error',e.message)}finally{busy.value=null} }
watch(()=>[props.projectId,props.refreshKey],load)
onMounted(()=>{load();timer=setInterval(load,15000)})
onBeforeUnmount(()=>{generation++;clearInterval(timer)})
</script>
<template>
  <div v-if="studies.length" class="mb-3 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
    <section v-for="g in studies" :key="g.study.id" class="workspace-card p-4">
      <div class="flex items-start justify-between gap-3"><div><h3 class="text-sm font-semibold">{{ g.study.name }}</h3><p class="mt-1 text-xs text-[#aaa3b3]">Optuna · {{ g.trials.length }} / {{ g.study.trial_limit }} trials · {{ g.study.state }}</p></div><button class="btn-secondary" type="button" @click="expanded=expanded===g.study.id?null:g.study.id">{{ expanded===g.study.id?'Hide':'Details' }}</button></div>
      <p v-if="g.trials.some(t=>t.validation_loss != null)" class="mt-3 text-xs text-[#cbb8e9]">Best validation loss: {{ Math.min(...g.trials.filter(t=>t.validation_loss != null).map(t=>t.validation_loss)).toFixed(4) }}</p>
      <div v-if="expanded===g.study.id" class="mt-3 space-y-3 border-t border-line pt-3 text-xs"><p class="text-[#aaa3b3]">Optuna suggests each trial from previous validation losses. Failed trials count toward the budget.</p><p v-for="(range,key) in g.study.search_space" :key="key" class="text-[#c6bfcd]">{{ key.replaceAll('_',' ') }}: {{ range[0] }} – {{ range[1] }}</p><div v-for="t in g.trials" :key="t.id" class="flex items-center justify-between gap-2"><button type="button" class="text-left text-violet-200 underline" @click="emit('view-run',t.id)">Trial {{ t.number }} · {{ t.status }}<span v-if="t.validation_loss != null"> · loss {{ t.validation_loss.toFixed(4) }}</span></button><span class="text-[#aaa3b3]">{{ Object.entries(t.params).map(([k,v])=>`${k}: ${typeof v==='number' && !Number.isInteger(v) ? v.toPrecision(3) : v}`).join(' · ') }}</span></div><div class="flex justify-end gap-2"><button v-if="g.study.state==='draft'" class="btn-primary" :disabled="busy || !canTrain" @click="action(g,'start')">Start optimization</button><button v-if="['draft','running'].includes(g.study.state)" class="btn-secondary" :disabled="busy" @click="action(g,'cancel')">Cancel study</button><button v-if="g.study.state!=='running' && !g.trials.some(t=>['queued','preparing','running','cancelling'].includes(t.status))" class="btn-secondary text-red-300" :disabled="busy" @click="remove(g)">Remove</button></div></div>
    </section>
  </div>
</template>
