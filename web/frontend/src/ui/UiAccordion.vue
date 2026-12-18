<script setup>
import { PlusIcon, MinusIcon } from '@heroicons/vue/24/outline'
import { ref } from 'vue'
import HelpPopover from './HelpPopover.vue'
defineProps({title:{type:String,required:true}, description:{type:String,default:''}, help:{type:String,default:''}, step:{type:[String,Number],default:null}})
const opened=ref(false)
const emit=defineEmits(['toggle'])
function onToggle(event){opened.value=event.target.open;emit('toggle',event)}
</script>
<template>
  <details class="ui-accordion" @toggle="onToggle">
    <summary class="ui-accordion__summary">
      <span v-if="step !== null" class="wizard-number">{{ step }}</span>
      <span class="ui-accordion__text"><span class="ui-accordion__title">{{ title }} <HelpPopover v-if="help" :label="`About ${title}`">{{ help }}</HelpPopover></span><span v-if="description" class="ui-accordion__description">{{ description }}</span></span>
      <slot name="summary"/>
      <span class="ui-accordion__icon" aria-hidden="true"><MinusIcon v-if="opened"/><PlusIcon v-else/></span>
    </summary>
    <div class="ui-accordion__body"><slot/></div>
  </details>
</template>
