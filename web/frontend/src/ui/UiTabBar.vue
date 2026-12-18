<script setup>
import {nextTick,ref} from 'vue'
const props=defineProps({modelValue:{type:String,required:true},tabs:{type:Array,required:true},prefix:{type:String,required:true},label:{type:String,default:'Sections'},vertical:Boolean})
const emit=defineEmits(['update:modelValue'])
const root=ref(null)
function select(id){if(id===props.modelValue)return;emit('update:modelValue',id);const content=root.value?.closest('.dialog-content');if(content)content.scrollTop=0}
function navigate(event,index){
 let next=index
 if(event.key==='ArrowRight' || (props.vertical && event.key==='ArrowDown'))next=(index+1)%props.tabs.length
 else if(event.key==='ArrowLeft' || (props.vertical && event.key==='ArrowUp'))next=(index-1+props.tabs.length)%props.tabs.length
 else if(event.key==='Home')next=0
 else if(event.key==='End')next=props.tabs.length-1
 else return
 event.preventDefault();select(props.tabs[next].id)
 nextTick(()=>root.value?.querySelectorAll('[role=tab]')[next]?.focus())
}
</script>
<template><div ref="root" class="ui-tab-bar" role="tablist" :aria-label="label" :aria-orientation="vertical ? 'vertical' : 'horizontal'"><button v-for="(tab,index) in tabs" :id="`${prefix}-tab-${tab.id}`" :key="tab.id" type="button" role="tab" :aria-selected="modelValue===tab.id" :aria-controls="`${prefix}-panel-${tab.id}`" :tabindex="modelValue===tab.id ? 0 : -1" :class="{'ui-tab-bar__tab--active':modelValue===tab.id}" class="ui-tab-bar__tab" @click="select(tab.id)" @keydown="navigate($event,index)">{{ tab.label }}<span v-if="tab.count != null" class="ui-tab-bar__count">{{ tab.count }}</span></button></div></template>
