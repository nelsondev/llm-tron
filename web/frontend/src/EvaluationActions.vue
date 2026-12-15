<script setup>
import { EyeIcon, StopIcon, ArrowPathIcon, TrashIcon, ClockIcon } from '@heroicons/vue/24/outline'
import PopoverMenu from './PopoverMenu.vue'
import MenuItem from './ui/MenuItem.vue'
import MenuInfo from './ui/MenuInfo.vue'
defineProps({task:{type:Object,required:true},busy:Boolean})
const emit=defineEmits(['view','cancel','retry','remove'])
</script>
<template><div class="flex items-center gap-1" @click.stop><PopoverMenu :label="`Actions for evaluation ${task.id}`"><template #default="{close}"><MenuInfo><div class="menu-value"><ClockIcon class="h-4 w-4"/><span>Status</span><span>{{ task.state }}</span></div></MenuInfo><MenuItem @click="close();emit('view',task.id)"><EyeIcon class="h-4 w-4"/> View evaluation</MenuItem><MenuItem v-if="['queued','running'].includes(task.state)"  :disabled="busy" @click="close();emit('cancel',task.id)"><StopIcon class="h-4 w-4"/> Cancel</MenuItem><MenuItem v-if="['completed','failed','interrupted','cancelled'].includes(task.state)"  :disabled="busy" @click="close();emit('retry',task.id)"><ArrowPathIcon class="h-4 w-4"/> Run again</MenuItem><MenuItem v-if="!['queued','running','cancelling'].includes(task.state)" class="text-red-300" :disabled="busy" @click="close();emit('remove',task.id)"><TrashIcon class="h-4 w-4"/> Remove</MenuItem></template></PopoverMenu></div></template>
