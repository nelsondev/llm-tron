<script setup>
defineProps({danger:{type:Boolean,default:false}})
</script>
<template><button type="button" class="ui-context-menu__item" :class="{'ui-context-menu__item--danger':danger}"><span class="ui-context-menu__item-content"><slot/></span><span v-if="$slots.trailing" class="ui-context-menu__item-trailing"><slot name="trailing"/></span></button></template>
