<script setup>
import { EyeIcon, ArrowDownTrayIcon, TrashIcon } from '@heroicons/vue/24/outline'
import PopoverMenu from './PopoverMenu.vue'
import MenuItem from './ui/MenuItem.vue'
import MenuInfo from './ui/MenuInfo.vue'
defineProps({version:{type:Object,required:true},busy:Boolean,exporting:Boolean})
const emit=defineEmits(['inspect','export','remove'])
</script>
<template><PopoverMenu :label="`Actions for snapshot ${version.name}`"><template #default="{close}"><MenuItem @click="close();emit('inspect',version)"><EyeIcon class="h-4 w-4"/> Inspect split</MenuItem><MenuItem :disabled="exporting" @click="close();emit('export',version)"><ArrowDownTrayIcon class="h-4 w-4"/> {{ exporting ? 'Exporting…' : 'Export ZIP' }}</MenuItem><MenuItem class="text-red-300" :disabled="busy" @click="close();emit('remove',version)"><TrashIcon class="h-4 w-4"/> Remove snapshot</MenuItem></template></PopoverMenu></template>
