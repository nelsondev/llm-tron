<script setup>
import { reactive, watch, onBeforeUnmount } from 'vue'
import { credentialScope, bindCredentialScope } from './inference-presets.js'
const props=defineProps({requirements:{type:Array,default:()=>[]},values:{type:Object,required:true},api:{type:Function,required:true},projectId:{type:[String,Number],required:true},disabled:Boolean})
const state=reactive({})
let generation=0,disposed=false
const request=(method,body)=>props.api('/auth/validator-credentials',{method,body:JSON.stringify(body)})
watch(()=>JSON.stringify([props.projectId,props.requirements]),async()=>{
 const current=++generation
 for(const item of props.requirements)bindCredentialScope(props.values,item.id,credentialScope(item,props.projectId))
 for(const item of props.requirements){
  const scope=credentialScope(item,props.projectId)
  if(!scope){state[item.id]={error:'Enter a valid service URL to save a token.'};continue}
  state[item.id]={loading:true,scope}
  try{
   const saved=await request('POST',scope)
   if(disposed || current!==generation)return
   const dirty=!!state[item.id]?.dirty
   if(saved.configured && !props.values[item.id])props.values[item.id]=saved.token
   state[item.id]={saved:!!saved.configured,dirty,scope}
  }catch(e){if(disposed || current!==generation)return;state[item.id]={error:e.message,scope}}
 }
},{immediate:true})
async function save(item){
 const current=state[item.id],token=props.values[item.id]?.trim()
 if(!current?.scope || !token)return
 state[item.id]={...current,busy:true,error:''}
 try{await request('PUT',{...current.scope,token});if(!disposed && JSON.stringify(state[item.id]?.scope)===JSON.stringify(current.scope))state[item.id]={...current,saved:true,dirty:props.values[item.id]?.trim()!==token,error:''}}
 catch(e){if(!disposed && JSON.stringify(state[item.id]?.scope)===JSON.stringify(current.scope))state[item.id]={...current,error:e.message}}
}
async function remove(item){
 const current=state[item.id];if(!current?.scope)return
 state[item.id]={...current,busy:true,error:''}
 try{await request('DELETE',current.scope);if(!disposed && JSON.stringify(state[item.id]?.scope)===JSON.stringify(current.scope)){delete props.values[item.id];state[item.id]={...current,saved:false,error:''}}}
 catch(e){if(!disposed && JSON.stringify(state[item.id]?.scope)===JSON.stringify(current.scope))state[item.id]={...current,error:e.message}}
}
onBeforeUnmount(()=>{disposed=true;generation++})
</script>
<template>
 <div v-for="item in requirements" :key="item.id" class="validator-credential">
  <label class="label">{{ item.label }}
   <input v-model="values[item.id]" :disabled="disabled" type="password" class="field" autocomplete="off" :aria-label="item.label" placeholder="Enter token" @input="state[item.id] && (state[item.id].dirty=true)"/>
  </label>
  <span class="validator-credential__endpoint">Sent to {{ item.endpoint }}</span>
  <div class="validator-credential__actions"><button type="button" class="btn-secondary" :disabled="disabled || state[item.id]?.busy || state[item.id]?.loading || !state[item.id]?.scope || !values[item.id]?.trim()" @click="save(item)">Save key</button><button v-if="state[item.id]?.saved" type="button" class="btn-secondary" :disabled="disabled || state[item.id]?.busy" @click="remove(item)">Remove</button><span role="status">{{ state[item.id]?.loading ? 'Checking saved key…' : state[item.id]?.error || (state[item.id]?.dirty ? 'Unsaved change' : state[item.id]?.saved ? 'Saved for your account' : 'Not saved') }}</span></div>
 </div>
</template>
