<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { ChevronRightIcon } from '@heroicons/vue/24/outline'
import UiContextMenu from './ui/UiContextMenu.vue'
import UiContextMenuItem from './ui/UiContextMenuItem.vue'
import { validatorCategories, validatorNodes } from './validator-nodes.js'
defineProps({disabled:Boolean})
const emit=defineEmits(['add'])
const active=ref(''),anchor=ref(null),flyout=ref(null),position=ref({left:8,top:8})
async function open(group,event){active.value=group;anchor.value=event.currentTarget;await nextTick();place()}
function setFlyout(element){if(element)flyout.value=element}
function place(){
  const element=flyout.value?.$el || flyout.value
  if(!anchor.value || !element)return
  const trigger=anchor.value.getBoundingClientRect(),box=element.getBoundingClientRect(),gap=4,pad=8
  const x=trigger.right+gap+box.width<=window.innerWidth-pad ? trigger.right+gap : trigger.left-box.width-gap
  position.value={left:Math.max(pad,Math.min(x,window.innerWidth-box.width-pad)),top:Math.max(pad,Math.min(trigger.top,window.innerHeight-box.height-pad))}
}
onMounted(()=>{window.addEventListener('resize',place);document.addEventListener('scroll',place,true)})
onBeforeUnmount(()=>{window.removeEventListener('resize',place);document.removeEventListener('scroll',place,true)})
</script>
<template><div class="graph-node-menu"><div v-for="group in validatorCategories" :key="group.label" class="graph-node-menu__group"><UiContextMenuItem class="graph-node-menu__category" :data-help="`Browse ${group.label.toLowerCase()}`" :aria-expanded="active===group.label" @mouseenter="open(group.label,$event)" @focus="open(group.label,$event)" @click="open(group.label,$event)"><component :is="group.icon" class="graph-node-menu__category-icon"/>{{ group.label }}<template #trailing><ChevronRightIcon class="graph-node-menu__arrow"/></template></UiContextMenuItem><Teleport to="body"><UiContextMenu v-if="active===group.label" :ref="setFlyout" class="graph-node-menu__flyout" :title="group.label" role="group" :aria-label="group.label" :style="{left:position.left+'px',top:position.top+'px'}" @click.stop><div v-for="section in group.sections" :key="section.label" class="graph-node-menu__section"><div class="graph-node-menu__section-label">{{ section.label }}</div><UiContextMenuItem v-for="kind in section.items" :key="kind" :data-help="validatorNodes[kind].summary" :disabled="disabled" @click="emit('add',kind)">{{ validatorNodes[kind].label }}</UiContextMenuItem></div></UiContextMenu></Teleport></div></div></template>
