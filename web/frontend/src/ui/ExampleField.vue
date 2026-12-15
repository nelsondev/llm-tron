<script setup>
defineProps({label:{type:String,required:true},status:{type:String,default:''}})
</script>
<template><div class="example-field"><div class="example-field__header"><span class="eyebrow">{{ label }}</span><span v-if="status" class="example-field__status" aria-live="polite">{{ status }}</span></div><slot /></div></template>
