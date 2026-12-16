<script setup>
import { computed, ref, watch } from 'vue'
import { ClipboardDocumentIcon, CheckCircleIcon, ServerStackIcon } from '@heroicons/vue/24/outline'
import { copyText } from './copy-text.js'
const props=defineProps({origin:{type:String,required:true},request:{type:Function,required:true},online:Boolean,workerName:{type:String,default:''},onboarding:Boolean})
const emit=defineEmits(['legacy','done'])
const step=ref(props.online ? 4 : 1)
const code=ref(''), lookedUpCode=ref(''), candidate=ref(null), busy=ref(false), error=ref(''), notice=ref('')
const normalized=computed(()=>code.value.trim().toUpperCase().replaceAll('-',''))
const address=ref(props.origin)
const appUrl=computed(()=>{try{const url=new URL(address.value.trim());return ['http:','https:'].includes(url.protocol) && !url.username && !url.password && url.pathname==='/' && !url.search && !url.hash ? url.origin : ''}catch{return ''}})
const isLoopback=computed(()=>{try{return ['localhost','127.0.0.1','[::1]'].includes(new URL(appUrl.value).hostname)}catch{return false}})
const command=computed(()=>`docker run -d --pull always --name llm-tron-worker --restart unless-stopped --gpus all -e LLM_TRON_URL='${appUrl.value}' -v llm-tron-worker:/work ghcr.io/nelsondev/llm-tron/worker:v1.0`)
const steps=['Start worker','Pair worker','Connected']
const activeStep=computed(()=>step.value===1?0:step.value===2?1:2)
watch(()=>props.online,online=>{if(online && (step.value===3 || props.onboarding))step.value=4})
async function copy(value) {try{await copyText(value);notice.value='Copied to clipboard'}catch{notice.value='Copy unavailable; select the text manually.'}}
async function lookup(){busy.value=true;error.value='';candidate.value=null;try{candidate.value=await props.request('/settings/worker-requests/lookup',{method:'POST',body:JSON.stringify({code:normalized.value})});lookedUpCode.value=normalized.value}catch(e){error.value=e.message}finally{busy.value=false}}
async function approve(){if(normalized.value!==lookedUpCode.value)return;busy.value=true;error.value='';try{await props.request('/settings/worker-requests/approve',{method:'POST',body:JSON.stringify({code:lookedUpCode.value})});step.value=3}catch(e){error.value=e.message}finally{busy.value=false}}
function next(){notice.value='';error.value='';step.value=2}
function back(){notice.value='';error.value='';candidate.value=null;step.value=1}
</script>
<template>
  <div class="worker-setup">
    <ol class="worker-setup__steps" aria-label="Worker setup progress">
      <li v-for="(label,index) in steps" :key="label" :class="{'is-current':index===activeStep,'is-done':index<activeStep}"><span>{{ index < activeStep ? '✓' : index + 1 }}</span>{{ label }}</li>
    </ol>
    <div v-if="step===1" class="worker-setup__body">
      <div><h2 class="worker-setup__title">Start your GPU worker</h2><p class="worker-setup__description">Run the worker on your GPU machine. It connects to this app and waits for your approval.</p></div>
      <p v-if="online" class="pairing-warning">A worker is already online. Stop it and wait until it shows offline before connecting another.</p>
      <div class="worker-setup__note"><strong>What you need</strong><span>Docker, an NVIDIA driver, and NVIDIA Container Toolkit on the GPU machine.</span></div>
      <div><label class="label">App address reachable from the GPU machine<input v-model="address" class="field" type="url" placeholder="http://192.168.1.10:8765" /></label><p v-if="isLoopback" class="worker-setup__hint">Using another machine? Enter this app’s LAN address.</p><p v-if="address && !appUrl" class="worker-setup__error">Enter an HTTP or HTTPS address without a path.</p><p v-if="appUrl.startsWith('http:')" class="worker-setup__hint">HTTP is unencrypted; use a trusted network.</p><p v-else-if="appUrl.startsWith('https:')" class="worker-setup__hint">The worker must trust this HTTPS certificate. For a private CA, use a trusted HTTP address or see the worker guide.</p></div>
      <div><p class="label">Run on your GPU machine</p><button type="button" class="pairing-copy" :disabled="!appUrl" @click="copy(command)"><code>{{ command }}</code><ClipboardDocumentIcon class="h-4 w-4 shrink-0"/></button><p class="worker-setup__hint">Click the command to copy it. For a private CA, see the worker guide.</p></div>
      <div class="worker-setup__actions"><button v-if="onboarding" type="button" class="btn-secondary" @click="emit('done')">Set up later</button><button type="button" class="btn-primary" :disabled="!appUrl || online" @click="next">Worker started <span aria-hidden="true">→</span></button></div>
    </div>
    <div v-else-if="step===2" class="worker-setup__body">
      <div><h2 class="worker-setup__title">Pair your worker</h2><p class="worker-setup__description">Find the code in the worker logs, then enter it below to confirm the connection.</p></div>
      <div><p class="label">Run on your GPU machine</p><button type="button" class="pairing-copy" @click="copy('docker logs llm-tron-worker')"><code>docker logs llm-tron-worker</code><ClipboardDocumentIcon class="h-4 w-4 shrink-0"/></button></div>
      <div><label class="label">Pairing code<input v-model="code" class="field" maxlength="9" autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="ABCDEFGH" @keydown.enter.prevent="lookup"/></label><button type="button" class="btn-secondary mt-3" :disabled="busy || normalized.length!==8" @click="lookup">{{ busy ? 'Checking…' : 'Find worker' }}</button></div>
      <div v-if="candidate && normalized===lookedUpCode" class="worker-setup__candidate"><ServerStackIcon class="h-5 w-5 shrink-0 text-[#80cdec]"/><div><strong>{{ candidate.name }}</strong><p>Check that the name and code match your worker before approving.</p></div></div>
      <div class="worker-setup__actions"><button type="button" class="btn-secondary" @click="back">Back</button><button type="button" class="btn-primary" :disabled="busy || online || !candidate || normalized!==lookedUpCode" @click="approve">{{ busy ? 'Approving…' : 'Approve worker' }}</button></div>
    </div>
    <div v-else-if="step===3" class="worker-setup__body worker-setup__status" role="status"><span class="worker-setup__spinner"></span><h2 class="worker-setup__title">Waiting for your worker</h2><p class="worker-setup__description">Approved! Your worker is connecting. This page will update automatically when it comes online.</p><p class="worker-setup__hint">Taking a while? Check <code>docker logs llm-tron-worker</code> on the GPU machine.</p><button v-if="onboarding" type="button" class="btn-secondary" @click="emit('done')">Finish later</button></div>
    <div v-else class="worker-setup__body worker-setup__status" role="status"><CheckCircleIcon class="h-12 w-12 text-[#9cfac4]"/><h2 class="worker-setup__title">{{ onboarding ? 'You’re all set' : 'Worker connected' }}</h2><p class="worker-setup__description">{{ workerName || 'Your worker' }} is online and ready for training and evaluations.</p><button type="button" class="btn-primary" @click="emit('done')">{{ onboarding ? 'Open workspace' : 'Done' }}</button></div>
    <p v-if="error" role="alert" class="worker-setup__error">{{ error }}</p><p v-if="notice" role="status" class="worker-setup__hint">{{ notice }}</p>
    <button v-if="!onboarding && step===1" type="button" class="self-start text-xs text-violet-300" @click="emit('legacy')">Use the existing setup helper instead</button>
  </div>
</template>
