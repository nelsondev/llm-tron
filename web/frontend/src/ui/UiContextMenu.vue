<script setup>
defineProps({title:{type:String,required:true}})
</script>
<template><div class="ui-context-menu"><div class="ui-context-menu__header">{{ title }}</div><div class="ui-context-menu__items"><slot/></div></div></template>
