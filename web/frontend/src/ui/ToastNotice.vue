<script setup>
import { CheckCircleIcon, ExclamationCircleIcon, XMarkIcon } from '@heroicons/vue/24/outline'
defineProps({message:{type:String,required:true},kind:{type:String,default:'success'}})
defineEmits(['dismiss'])
</script>
<template>
  <div class="toast-notice" :class="`toast-notice--${kind}`" :role="kind === 'error' ? 'alert' : 'status'">
    <component :is="kind === 'error' ? ExclamationCircleIcon : CheckCircleIcon" class="toast-notice__icon" aria-hidden="true"/>
    <p class="toast-notice__message">{{ message }}</p>
    <button type="button" class="toast-notice__close" aria-label="Dismiss notification" @click="$emit('dismiss')"><XMarkIcon aria-hidden="true"/></button>
  </div>
</template>
