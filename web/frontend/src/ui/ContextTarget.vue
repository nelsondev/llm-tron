<script setup>
import {nextTick,onBeforeUnmount,ref} from 'vue'
import UiContextMenu from './UiContextMenu.vue'
import UiContextMenuItem from './UiContextMenuItem.vue'
defineOptions({inheritAttrs:false})
const props=defineProps({as:{type:String,default:'div'},menuTitle:{type:String,required:true},menuItems:{type:Array,default:()=>[]}})
const emit=defineEmits(['context-action'])
const root=ref(null),popup=ref(null),opened=ref(false),position=ref({left:8,top:8})
let pressTimer=null,consumeTimer=null,start=null,consumed=false,disposed=false,origin=null
function cancelPress(){clearTimeout(pressTimer);pressTimer=null;start=null}
function detach(){document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',keydown);document.removeEventListener('scroll',onScroll,true);window.removeEventListener('resize',onResize)}
function close(restore=false){opened.value=false;cancelPress();detach();if(restore)origin?.focus?.();origin=null}
function outside(event){if(opened.value && !popup.value?.$el?.contains(event.target))close()}
function keydown(event){if(!opened.value)return;if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close(true);return}if(!['ArrowDown','ArrowUp','Home','End'].includes(event.key))return;const items=[...(popup.value?.$el?.querySelectorAll('button:not(:disabled)') || [])];if(!items.length)return;const current=items.indexOf(document.activeElement),next=event.key==='Home'?0:event.key==='End'?items.length-1:event.key==='ArrowDown'?(current+1)%items.length:(current-1+items.length)%items.length;event.preventDefault();items[next].focus()}
async function open(x,y){if(!props.menuItems.length)return;cancelPress();origin=document.activeElement;opened.value=true;document.addEventListener('pointerdown',outside);document.addEventListener('keydown',keydown);document.addEventListener('scroll',onScroll,true);window.addEventListener('resize',onResize);await nextTick();if(disposed || !opened.value)return;const element=popup.value?.$el;if(!element)return;const box=element.getBoundingClientRect();position.value={left:Math.max(8,Math.min(x,window.innerWidth-box.width-8)),top:Math.max(8,Math.min(y,window.innerHeight-box.height-8))};element.querySelector('button:not(:disabled)')?.focus({preventScroll:true})}
function context(event){if(!props.menuItems.length)return;event.preventDefault();event.stopPropagation();const rect=root.value.getBoundingClientRect(),keyboard=!Number.isFinite(event.clientX) || (event.clientX===0 && event.clientY===0);void open(keyboard?rect.left:event.clientX,keyboard?rect.bottom:event.clientY)}
function rootKey(event){if(event.key==='ContextMenu' || (event.shiftKey && event.key==='F10'))context(event)}
function down(event){if(event.pointerType!=='touch' || !props.menuItems.length || event.target.closest('input,textarea,select,a,[contenteditable],details,button:not(.chat-history__select)'))return;cancelPress();start={x:event.clientX,y:event.clientY};pressTimer=setTimeout(()=>{if(!start)return;consumed=true;clearTimeout(consumeTimer);consumeTimer=setTimeout(()=>{consumed=false},1000);void open(start.x,start.y)},550)}
function move(event){if(start && Math.hypot(event.clientX-start.x,event.clientY-start.y)>10)cancelPress()}
function click(event){if(consumed){consumed=false;clearTimeout(consumeTimer);event.preventDefault();event.stopImmediatePropagation()}}
function choose(item){if(item.disabled)return;close(true);emit('context-action',item.id)}
onBeforeUnmount(()=>{disposed=true;cancelPress();clearTimeout(consumeTimer);detach()})
function onScroll(event){if(opened.value && !popup.value?.$el?.contains(event.target))close()}
function onResize(){close()}
</script>
<template><component :is="as" ref="root" v-bind="$attrs" :aria-haspopup="menuItems.length ? 'menu' : undefined" :aria-expanded="menuItems.length ? opened : undefined" :aria-description="menuItems.length ? 'More actions: right-click, touch and hold, or press Shift+F10.' : undefined" @contextmenu="context" @keydown="rootKey" @pointerdown="down" @pointermove="move" @pointerup="cancelPress" @pointercancel="cancelPress" @click.capture="click"><slot/></component><Teleport to="body"><UiContextMenu v-if="opened" ref="popup" class="card-context-menu" :title="menuTitle" :style="{left:position.left+'px',top:position.top+'px'}" role="menu" :aria-label="menuTitle" @contextmenu.prevent><UiContextMenuItem v-for="item in menuItems" :key="item.id" role="menuitem" :danger="item.danger" :disabled="item.disabled" @click="choose(item)"><component :is="item.icon" v-if="item.icon"/>{{ item.label }}</UiContextMenuItem></UiContextMenu></Teleport></template>
