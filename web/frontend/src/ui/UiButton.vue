<script setup>
defineProps({variant:{type:String,default:'secondary',validator:value=>['primary','secondary','icon'].includes(value)}})
</script>
<template><button :class="variant==='icon' ? 'icon-control' : `btn-${variant}`"><slot /></button></template>
