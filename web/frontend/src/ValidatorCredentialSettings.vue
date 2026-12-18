<script setup>
import {ref,onMounted} from 'vue'
const props=defineProps({api:{type:Function,required:true}})
const entries=ref([]),loading=ref(true),error=ref(''),removing=ref('')
async function load(){loading.value=true;error.value='';try{entries.value=(await props.api('/auth/validator-credentials')).credentials || []}catch(e){error.value=e.message}finally{loading.value=false}}
async function remove(entry){const key=`${entry.slot}:${entry.endpoint}`;removing.value=key;error.value='';try{await props.api('/auth/validator-credentials',{method:'DELETE',body:JSON.stringify(entry)});entries.value=entries.value.filter(item=>item.slot!==entry.slot || item.endpoint!==entry.endpoint)}catch(e){error.value=e.message}finally{removing.value=''}}
const label=slot=>slot.startsWith('provider:') ? ({openai:'OpenAI',gemini:'Gemini',claude:'Claude'}[slot.slice(9)] || slot) : `Project ${slot.split(':')[1]} · node ${slot.split(':')[3]}`
onMounted(load)
</script>
<template><section class="settings-section"><h2 class="section-title">Validator keys</h2><p class="mt-2 text-xs leading-relaxed text-[#aaa3b3]">Saved keys are private to your account and encrypted on this server. Add or replace a key from its validator node.</p><p v-if="loading" class="mt-3 text-xs text-[#aaa3b3]" role="status">Loading saved keys…</p><p v-else-if="!entries.length" class="mt-3 text-xs text-[#aaa3b3]">No saved validator keys.</p><div v-else class="worker-credentials"><div v-for="entry in entries" :key="`${entry.slot}:${entry.endpoint}`" class="worker-credential"><span class="min-w-0"><strong>{{ label(entry.slot) }}</strong><span class="validator-credential__endpoint">{{ entry.endpoint }}</span></span><button type="button" class="text-xs text-red-300" :disabled="!!removing" @click="remove(entry)">Remove</button></div></div><p v-if="error" role="alert" class="mt-3 text-xs text-red-300">{{ error }} <button type="button" class="underline" @click="load">Retry</button></p></section></template>
