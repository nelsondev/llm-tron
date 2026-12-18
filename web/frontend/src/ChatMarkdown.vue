<script setup>
import {computed} from 'vue'
import {renderChatMarkdown} from './chat-markdown.js'
import {copyText} from './copy-text.js'
const props=defineProps({value:{type:String,default:''}})
const html=computed(()=>renderChatMarkdown(props.value))
async function copyCode(event){const button=event.target.closest('.chat-code__copy');if(!button || !event.currentTarget.contains(button))return;const code=button.closest('.chat-code')?.querySelector('pre code');if(!code)return;try{await copyText(code.textContent || '');button.textContent='Copied';setTimeout(()=>{if(button.isConnected)button.textContent='Copy'},1800)}catch{button.textContent='Could not copy';setTimeout(()=>{if(button.isConnected)button.textContent='Copy'},1800)}}
</script>
<template><div class="chat-markdown" @click="copyCode" v-html="html"/></template>
