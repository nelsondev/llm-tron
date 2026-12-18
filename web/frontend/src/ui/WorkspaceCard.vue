<script setup>
import ContextTarget from './ContextTarget.vue'
defineOptions({inheritAttrs:false})
defineProps({contextTitle:{type:String,default:''},contextItems:{type:Array,default:()=>[]}})
defineEmits(['context-action'])
</script>
<template><ContextTarget as="article" class="panel workspace-card" v-bind="$attrs" :menu-title="contextTitle" :menu-items="contextItems" @context-action="$emit('context-action',$event)"><template v-if="$slots.header || $slots.actions"><header v-if="$slots.header" class="workspace-card__header"><slot name="header"/></header><div class="workspace-card__body"><slot/></div><footer v-if="$slots.actions" class="workspace-card__actions"><slot name="actions"/></footer></template><slot v-else/></ContextTarget></template>
