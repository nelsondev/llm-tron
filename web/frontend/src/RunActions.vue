<script setup>
import { computed } from 'vue'
import { EyeIcon, PlayIcon, StopIcon, ArrowPathIcon, TrashIcon, CpuChipIcon, ClockIcon, CircleStackIcon, AdjustmentsHorizontalIcon } from '@heroicons/vue/24/outline'
import PopoverMenu from './PopoverMenu.vue'
import MenuItem from './ui/MenuItem.vue'
import MenuInfo from './ui/MenuInfo.vue'
const props=defineProps({run:{type:Object,required:true},busy:Boolean,canQueue:Boolean,canCancel:Boolean})
const emit=defineEmits(['view','queue','cancel','retry','remove'])
const config=computed(()=>{try{return typeof props.run.config==='string' ? JSON.parse(props.run.config) : props.run.config || {}}catch{return {}}})
const terminal=computed(()=>['completed','failed','interrupted','cancelled'].includes(props.run.status))
const active=computed(()=>['queued','preparing','running'].includes(props.run.status))
function choose(name,close){close();emit(name,props.run.id)}
</script>
<template><div class="flex items-center gap-1" @click.stop><button v-if="run.status==='draft' && canQueue" type="button" class="icon-control text-[#9ed8b4] disabled:cursor-not-allowed disabled:opacity-50" :disabled="busy" :aria-label="`Queue ${run.name}`" :title="`Queue ${run.name}`" @click="emit('queue',run.id)"><PlayIcon class="h-4 w-4"/></button><PopoverMenu :label="`Actions for ${run.name}`"><template #default="{close}"><MenuInfo><div class="menu-value"><CpuChipIcon class="h-4 w-4"/><span>Model</span><span class="truncate text-right">{{ run.base_model?.split('/').at(-1) || '—' }}</span></div><div class="menu-value"><CircleStackIcon class="h-4 w-4"/><span>Dataset</span><span>#{{ run.version_id }}</span></div><div class="menu-value"><AdjustmentsHorizontalIcon class="h-4 w-4"/><span>Steps</span><span>{{ config.steps ?? '—' }}</span></div><div class="menu-value"><ClockIcon class="h-4 w-4"/><span>Status</span><span>{{ run.status }}</span></div></MenuInfo><div><MenuItem @click="choose('view',close)"><EyeIcon class="h-4 w-4"/> View run</MenuItem><MenuItem v-if="run.status==='draft' && canQueue"  :disabled="busy" @click="choose('queue',close)"><PlayIcon class="h-4 w-4"/> Queue run</MenuItem><MenuItem v-if="active && canCancel"  :disabled="busy" @click="choose('cancel',close)"><StopIcon class="h-4 w-4"/> Cancel</MenuItem><MenuItem v-if="terminal"  :disabled="busy" @click="choose('retry',close)"><ArrowPathIcon class="h-4 w-4"/> Edit &amp; rerun</MenuItem><MenuItem v-if="!active && run.status!=='cancelling'" class="text-red-300" :disabled="busy" @click="choose('remove',close)"><TrashIcon class="h-4 w-4"/> Remove</MenuItem></div></template></PopoverMenu></div></template>
