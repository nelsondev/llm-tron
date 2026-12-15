<script setup>
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import ColoredTextarea from './ColoredTextarea.vue'
import ExampleField from './ui/ExampleField.vue'
const props=defineProps({example:{type:Object,required:true},field:{type:String,required:true},save:{type:Function,required:true}})
const draft=ref(props.example[props.field] || ''), baseline=ref(props.example[props.field] || ''), saving=ref(false), error=ref('')
const raw=computed(()=>props.example[props.field] || '')
const dirty=computed(()=>draft.value!==baseline.value)
let timer, disposed=false
function schedule(){clearTimeout(timer);error.value='';if(dirty.value)timer=setTimeout(submit,800)}
async function submit(){clearTimeout(timer);if(!dirty.value || saving.value)return;if(!draft.value.trim()){error.value='This field cannot be empty; changes are not saved.';return} const value=draft.value;const expected=Object.fromEntries(['input','output','label_origin','review_state','group_key'].map(k=>[k,props.example[k]]));expected[props.field]=baseline.value;saving.value=true;error.value='';try{await props.save(props.example,props.field,value,expected);baseline.value=value}catch(e){error.value=`Not saved: ${e.message}`}finally{saving.value=false;if(!error.value && dirty.value){if(disposed)submit();else schedule()}}}
watch(draft, schedule)
watch(()=>props.example.id,()=>{clearTimeout(timer);draft.value=raw.value;baseline.value=raw.value;error.value=''})
watch(raw,(value,old)=>{if(draft.value===old && baseline.value===old){baseline.value=value;draft.value=value}})
onBeforeUnmount(()=>{disposed=true;clearTimeout(timer);if(dirty.value && !saving.value)submit()})
</script>
<template><ExampleField @click.stop :label="field==='input'?'Input':'Expected output'" :status="error ? 'Not saved' : saving ? 'Saving…' : dirty ? 'Editing…' : 'Saved'"><ColoredTextarea v-model="draft" :label="`${field==='input'?'Input':'Expected output'} for example ${example.id}`" @focusout="submit" @keydown.meta.s.prevent="submit" @keydown.ctrl.s.prevent="submit"/><p v-if="error" role="alert" class="example-field__error">{{ error }} <button type="button" class="underline" @click="submit">Retry</button></p></ExampleField></template>
