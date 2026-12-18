<script setup>
defineProps({title:{type:String,required:true},context:{type:String,default:''},helpText:{type:String,default:null}})
</script>
<template>
<header class="workspace-page-header">
  <div class="workspace-page-header__top"><div class="workspace-page-header__title"><h1>{{ title }}</h1><span v-if="context">{{ context }}</span></div><div class="workspace-page-header__right"><span v-if="helpText!==null" class="workspace-page-header__help" aria-hidden="true">{{ helpText || 'Hover a control for a quick tip' }}</span></div></div>
  <div class="workspace-page-header__toolbar"><slot name="toolbar"/></div>
</header>
</template>
