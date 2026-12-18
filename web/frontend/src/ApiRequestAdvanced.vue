<script setup>
import { defineAsyncComponent } from 'vue'
import SettingField from './ui/SettingField.vue'
const CodeEditor=defineAsyncComponent(()=>import('./CodeEditor.vue'))
const props=defineProps({node:{type:Object,required:true}})
const emit=defineEmits(['update'])
const set=(key,value)=>emit('update',props.node.id,key,value)
</script>
<template>
<div class="api-request-advanced">
  <SettingField :id="`node-api-method-${node.id}`" label="Method"><select :id="`node-api-method-${node.id}`" :value="node.api_method" class="field" @change="set('api_method',$event.target.value)"><option>POST</option><option>GET</option></select></SettingField>
  <SettingField v-if="node.api_method==='POST'" :id="`node-api-body-${node.id}`" label="JSON request body" data-help="Use JSON with input, text, reference, or value placeholders inside strings." help="Place placeholders inside JSON strings. They are escaped automatically. The browser sends this data to the API when checks are run."><textarea :id="`node-api-body-${node.id}`" :value="node.api_body" class="field font-mono" rows="8" maxlength="5000" @input="set('api_body',$event.target.value)"></textarea></SettingField>
  <p v-if="node.api_method==='POST'" class="inspector-section__hint">Placeholders: <code v-pre>{{input}}</code>, <code v-pre>{{text}}</code>, <code v-pre>{{reference}}</code>, <code v-pre>{{value}}</code>.</p>
  <div class="inspector-expression"><div class="inspector-section__field-label">Response expression</div><CodeEditor :model-value="node.api_expression" :label="`${node.name} response expression`" initial-language="javascript" expression :max-length="2000" placeholder-text="response.response.trim() === 'PASS'" @update:model-value="set('api_expression',$event)"/><p class="inspector-section__hint">Use <code>response</code> for the returned JSON; return true, false, a number, or {pass, message}.</p></div>
</div>
</template>
