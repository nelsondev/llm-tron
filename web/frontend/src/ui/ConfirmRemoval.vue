<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { ClipboardDocumentIcon, ExclamationTriangleIcon } from '@heroicons/vue/24/outline'
import StandardDialog from '../StandardDialog.vue'
const props=defineProps({name:{type:String,required:true},description:{type:String,required:true}})
const emit=defineEmits(['confirm','cancel'])
const typed=ref(''), copyState=ref(''), field=ref(null)
const matches=computed(()=>typed.value===props.name)
onMounted(()=>nextTick(()=>field.value?.focus()))
async function copyName(){try{await navigator.clipboard.writeText(props.name);copyState.value='Copied';field.value?.focus()}catch{copyState.value='Copy unavailable; select the name above.'}}
</script>
<template><StandardDialog title="Confirm removal" eyebrow="Please confirm" @close="emit('cancel')"><div class="confirmation-body"><div class="confirmation-intro"><ExclamationTriangleIcon class="confirmation-icon" aria-hidden="true"/><p>{{ description }}</p></div><p class="confirmation-label">Type the name below to confirm. Click it to copy.</p><button type="button" class="confirmation-name" :title="`Copy ${name}`" @click="copyName"><span>{{ name }}</span><ClipboardDocumentIcon class="h-4 w-4" aria-hidden="true"/></button><p v-if="copyState" class="confirmation-copy-status" role="status">{{ copyState }}</p><label class="label confirmation-input">Name<input ref="field" v-model="typed" class="field" autocomplete="off" autocapitalize="off" spellcheck="false" :aria-label="`Type ${name} to confirm removal`" @keydown.enter.prevent="matches && emit('confirm')"/></label></div><template #actions><button type="button" class="btn-secondary" @click="emit('cancel')">Cancel</button><button type="button" class="btn-danger" :disabled="!matches" @click="emit('confirm')">Remove</button></template></StandardDialog></template>
