<script setup>
import { computed, ref } from 'vue'
import { highlightEditable } from './example-format.js'
const props=defineProps({modelValue:{type:String,default:''},label:{type:String,required:true},disabled:Boolean,required:Boolean})
const emit=defineEmits(['update:modelValue'])
const backdrop=ref(null)
const html=computed(()=>highlightEditable(props.modelValue)+'\n')
function scroll(e){if(backdrop.value){backdrop.value.scrollTop=e.target.scrollTop;backdrop.value.scrollLeft=e.target.scrollLeft}}
</script>
<template><div class="colored-textarea"><pre ref="backdrop" class="colored-textarea__layer example-code" aria-hidden="true" v-html="html"></pre><textarea class="colored-textarea__layer colored-textarea__input" :value="modelValue" :aria-label="label" :disabled="disabled" :required="required" spellcheck="false" @input="emit('update:modelValue',$event.target.value)" @scroll="scroll"></textarea></div></template>
