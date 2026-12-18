<script setup>
import { PlayIcon, ForwardIcon, StopIcon } from '@heroicons/vue/24/solid'
import SettingField from './ui/SettingField.vue'
import ValidatorCredentials from './ValidatorCredentials.vue'
const props=defineProps({draft:{type:Object,required:true},state:{type:Object,required:true},validation:{type:String,default:''},providers:{type:Array,default:()=>[]},hasExternal:Boolean,api:{type:Function,required:true},projectId:{type:[String,Number],required:true}})
const emit=defineEmits(['start','next','stop'])
</script>
<template>
<div class="validator-test">
  <div><h4>Try your validator</h4><p class="inspector-section__hint">Send a sample response through the graph. This does not run a model or save an evaluation.</p></div>
  <SettingField id="test-input" label="Example input" help="The prompt or question given to the model."><textarea id="test-input" v-model="draft.input" :disabled="state.running" class="field" rows="2" maxlength="16000" placeholder="What was the model asked?"/></SettingField>
  <SettingField id="test-reference" label="Expected output (optional)" help="Reference text for nodes that compare against an expected answer."><textarea id="test-reference" v-model="draft.reference" :disabled="state.running" class="field" rows="2" maxlength="16000" placeholder="A reference answer"/></SettingField>
  <SettingField id="test-speed" label="Step speed" help="Automatic modes pause between nodes; Stepped waits for you before each node."><select id="test-speed" v-model="draft.speed" class="field" :disabled="state.running"><option value="instant">Instant</option><option value="fast">Fast</option><option value="normal">Normal</option><option value="slow">Slow</option><option value="manual">Stepped</option></select></SettingField>
  <ValidatorCredentials :api="api" :project-id="projectId" :requirements="providers" :values="draft.keys" :disabled="state.running"/>
  <p v-if="hasExternal" class="inspector-section__hint">Running this test sends its sample text to configured services. Saved keys are private to your account and are not included in the graph.</p>
  <p v-if="validation" class="validator-inspector__warning">{{ validation }}</p>
  <p v-else-if="state.error" role="alert" class="validator-inspector__warning">{{ state.error }}</p>
  <div class="validator-test__actions">
    <button v-if="!state.running" type="button" class="btn-primary" :disabled="!!validation || !draft.output.trim() || providers.some(item=>!draft.keys[item.id]?.trim())" @click="emit('start')"><PlayIcon/> Run test</button>
    <template v-else><button v-if="draft.speed==='manual'" type="button" class="btn-primary" :disabled="!state.waiting" @click="emit('next')"><ForwardIcon/> Next step</button><button type="button" class="btn-secondary" @click="emit('stop')"><StopIcon/> Stop</button></template>
  </div>
  <div v-if="state.message" class="validator-test__status" role="status">{{ state.message }}</div>
  <p class="inspector-section__hint">Enter the model response in the Model Output node, then press play.</p>
</div>
</template>
