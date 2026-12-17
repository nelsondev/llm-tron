<script setup>
import HelpPopover from './HelpPopover.vue'
defineProps({ id:{type:String,required:true}, label:{type:String,required:true}, help:{type:String,default:''} })
</script>
<template><div class="setting-field"><div class="setting-field__heading"><label :for="id">{{ label }}</label><HelpPopover v-if="help" :label="`About ${label}`">{{ help }}</HelpPopover></div><slot/></div></template>
