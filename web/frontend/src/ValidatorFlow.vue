<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import UiButton from './ui/UiButton.vue'
import ValidatorValueFields from './ValidatorValueFields.vue'
import { valueNodeKinds, valuePorts, valueOutputType } from './validator-values.js'
import WorkspacePageHeader from './ui/WorkspacePageHeader.vue'
import UiContextMenu from './ui/UiContextMenu.vue'
import UiContextMenuItem from './ui/UiContextMenuItem.vue'
import GraphNodeMenu from './GraphNodeMenu.vue'
import { nodeLabel, validatorNodes } from './validator-nodes.js'
import { presetFor, readPresetFields, updatePresetField } from './inference-presets.js'
import { embeddingMetrics, mathOperations, mathOperationGroups } from './validator-math.js'
import { GRID_SIZE, snapToGrid, scoreOnly, numericOnly } from './validator-graph.js'
import { PlusIcon, TrashIcon, LinkSlashIcon, CursorArrowRaysIcon, MagnifyingGlassPlusIcon, MagnifyingGlassMinusIcon, ArrowsPointingOutIcon, SquaresPlusIcon, PlayIcon, ArrowUpTrayIcon, ArrowDownTrayIcon, RectangleStackIcon } from '@heroicons/vue/24/outline'
const props=defineProps({steps:{type:Array,required:true},edges:{type:Array,required:true},selectedId:{type:String,default:''},kinds:{type:Array,required:true},saveState:{type:String,default:''},source:{type:Object,required:true},projectName:{type:String,default:''},testOutput:{type:String,default:''},testState:{type:Object,default:()=>({})}})
const emit=defineEmits(['select','connect','disconnect','disconnect-edge','move','update','add','remove','organize','test-output','test-play','import-graph','export-graph','graph-library'])
const area=ref(null),flow=ref(null),viewport=ref(null),zoom=ref(1),pending=ref(null),pointer=ref(null),menu=ref(null),menuElement=ref(null),gridScroll=ref({x:0,y:0}),hoverHelp=ref(''),panning=ref(false), wireStart=ref(null)
let suppressCanvasClick=false,viewportObserver,lastViewportSize,nodeContentObserver
const nodeContentElements=new Map(),contentBottoms=ref({})
const width=252,origin=5500
const selectedNode=computed(()=>props.selectedId==='source'?{id:'source',kind:'source'}:props.steps.find(n=>n.id===props.selectedId))
const checkCount=computed(()=>props.steps.filter(n=>n.kind!=='result').length)
const extent={width:11000,height:11000}
function position(id){return id==='source'?props.source:props.steps.find(s=>s.id===id)}
function outputPoint(id,when){const n=position(id);if(!n)return null;return {x:n.x+origin+width,y:n.y+origin+(id==='source'?88:({always:60,pass:96,fail:132}[when]))}}
function incoming(id){return props.edges.filter(edge=>edge.to===id)}
function inputY(id,index=0){const ports=valuePorts(position(id));return ports ? (ports.length===1?88:68+index*38) : incoming(id).length>1 ? 48+index*16 : 88}
function inputPoint(id,edge=null){const n=position(id),ports=valuePorts(n),index=ports ? ports.findIndex(port=>port.id===(edge?.port ?? null)) : edge ? incoming(id).findIndex(item=>item.from===edge.from && item.to===edge.to && (item.port||'')===(edge.port||'')) : 0;return n?{x:n.x+origin,y:n.y+origin+inputY(id,Math.max(index,0))}:null}
function inputPorts(node){const ports=valuePorts(node);return ports ? ports.map(port=>({...port,edge:incoming(node.id).find(edge=>(edge.port ?? null)===port.id)})) : (incoming(node.id).length?incoming(node.id).map(edge=>({id:edge.from,label:'Input',type:'any',edge})):[{id:'',label:'Input',type:'any',edge:null}])}
function outputPorts(node){
  const score=['embedding','cross_encoder'].includes(node.kind),number=['number_math','number_clamp','list'].includes(node.kind) || valueNodeKinds.includes(node.kind)
  const ports=[['always',60,score?'Score':number?'Value':'Always'],['pass',96,'Pass'],['fail',132,'Fail']]
  return numericOnly(node) ? ports.filter(([when])=>when==='always' || props.edges.some(edge=>edge.from===node.id && edge.when===when)) : ports
}
function measureNodeContent(id,element){
  if(!element)return
  const bottom=element.offsetTop+element.offsetHeight
  if(bottom>0 && contentBottoms.value[id]!==bottom)contentBottoms.value={...contentBottoms.value,[id]:bottom}
}
function setNodeContent(id,element){
  const previous=nodeContentElements.get(id)
  if(previous===element)return
  if(previous)nodeContentObserver?.unobserve(previous)
  if(element){nodeContentElements.set(id,element);nodeContentObserver?.observe(element);nextTick(()=>measureNodeContent(id,element))}
  else nodeContentElements.delete(id)
}
function nodeHeight(node){
  const ports=inputPorts(node),lastInput=ports.length?inputY(node.id,ports.length-1):0
  const lastOutput=node.kind==='result'?0:Math.max(0,...outputPorts(node).map(([,top])=>top))
  return Math.max(120,lastInput+18,lastOutput+18,(contentBottoms.value[node.id] ?? 160)+16)
}
function curve(a,b){const bend=Math.max(70,Math.abs(b.x-a.x)*.45);return `M ${a.x} ${a.y} C ${a.x+bend} ${a.y}, ${b.x-bend} ${b.y}, ${b.x} ${b.y}`}
function point(event){const rect=area.value.getBoundingClientRect();return {x:Math.max(-5000,Math.min(5000,(event.clientX-rect.left)/zoom.value-origin)),y:Math.max(-5000,Math.min(5000,(event.clientY-rect.top)/zoom.value-origin))}}
function changeZoom(next,clientX,clientY){
  const view=viewport.value;if(!view)return
  const rect=view.getBoundingClientRect(),x=clientX ?? rect.left+view.clientWidth/2,y=clientY ?? rect.top+view.clientHeight/2
  const localX=x-rect.left,localY=y-rect.top,old=zoom.value,newZoom=Math.max(.3,Math.min(2,next))
  const canvasX=(view.scrollLeft+localX)/old,canvasY=(view.scrollTop+localY)/old
  zoom.value=newZoom
  nextTick(()=>{view.scrollLeft=canvasX*newZoom-localX;view.scrollTop=canvasY*newZoom-localY;syncGrid()})
}
function onWheel(event){if(event.target.closest('input,textarea,select'))return;event.preventDefault();changeZoom(zoom.value*Math.exp(-Math.max(-120,Math.min(120,event.deltaY))*.0015),event.clientX,event.clientY)}
let endPan=null
function startPan(event){
  if(event.button!==1)return
  event.preventDefault();event.stopPropagation();cancel();panning.value=true
  const view=viewport.value,startX=event.clientX,startY=event.clientY,left=view.scrollLeft,top=view.scrollTop
  const update=e=>{view.scrollLeft=left-(e.clientX-startX);view.scrollTop=top-(e.clientY-startY)}
  endPan=()=>{panning.value=false;window.removeEventListener('pointermove',update);window.removeEventListener('pointerup',endPan);endPan=null}
  window.addEventListener('pointermove',update);window.addEventListener('pointerup',endPan)
}
function edit(node,key,value){emit('update',node.id,key,value)}
function editPreset(node,field,value){const changes=updatePresetField(node,field,value);if(changes)for(const [key,next] of Object.entries(changes))edit(node,key,next)}
function begin(event,from,when){if(event.button!==0)return;event.preventDefault();event.stopPropagation();pending.value={from,when};{const p=point(event);pointer.value={x:p.x+origin,y:p.y+origin}};wireStart.value={x:event.clientX,y:event.clientY};window.addEventListener('pointermove',wireMove);window.addEventListener('pointerup',wireEnd,{once:true})}
function beginInput(event,id,edge=null,port=null){
  if(event.button!==0 || pending.value)return
  event.preventDefault();event.stopPropagation();emit('select',id)
  pending.value={reverseTo:id,detach:edge,port};{const p=point(event);pointer.value={x:p.x+origin,y:p.y+origin}};wireStart.value={x:event.clientX,y:event.clientY}
  window.addEventListener('pointermove',wireMove);window.addEventListener('pointerup',wireEnd,{once:true})
}
function wireMove(event){const p=point(event);pointer.value={x:p.x+origin,y:p.y+origin}}
function wireEnd(event){
  window.removeEventListener('pointermove',wireMove)
  const hit=document.elementFromPoint(event.clientX,event.clientY),target=hit?.closest('[data-input]'),output=hit?.closest('[data-output]')
  const moved=wireStart.value && Math.hypot(event.clientX-wireStart.value.x,event.clientY-wireStart.value.y)>6
  if(pending.value?.reverseTo){
    if(moved && output)emit('connect',output.dataset.output,pending.value.reverseTo,output.dataset.when,pending.value.detach,pending.value.port)
    else if(moved && !hit?.closest('.graph-node')){if(pending.value.detach)emit('disconnect-edge',pending.value.detach.from,pending.value.detach.to,pending.value.detach.port);if(hit?.closest('.graph-canvas')){suppressCanvasClick=true;setTimeout(()=>{suppressCanvasClick=false},0);showMenu({x:event.clientX,y:event.clientY,node:'',position:point(event),connection:{to:pending.value.reverseTo,port:pending.value.port}});return}}
    pending.value=null;pointer.value=null;return
  }
  if(target && pending.value){emit('connect',pending.value.from,target.dataset.input,pending.value.when,null,target.dataset.port || null);pending.value=null;pointer.value=null;return}
  if(moved && hit?.closest('.graph-canvas') && !hit.closest('.graph-node') && pending.value){suppressCanvasClick=true;setTimeout(()=>{suppressCanvasClick=false},0);showMenu({x:event.clientX,y:event.clientY,node:'',position:point(event),connection:{...pending.value}});{const p=point(event);pointer.value={x:p.x+origin,y:p.y+origin}}}
}
function dragWire(event,edge){
  if(event.button!==0)return
  const p=point(event),end=inputPoint(edge.to,edge)
  if(end && Math.hypot(p.x+origin-end.x,p.y+origin-end.y)<=32/zoom.value)beginInput(event,edge.to,edge,edge.port || null)
}

function canvasClick(){if(!suppressCanvasClick)cancel()}
function connectInput(id,port=null){if(pending.value?.from){emit('connect',pending.value.from,id,pending.value.when,null,port);pending.value=null;pointer.value=null}}
function startMove(event,node){
  if(event.button!==0)return
  event.preventDefault();flow.value?.focus({preventScroll:true});emit('select',node.id)
  const start=point(event),original={x:node.x,y:node.y};let moved=false
  function update(e){const p=point(e);moved ||= Math.hypot(p.x-start.x,p.y-start.y)>2;if(moved)emit('move',node.id,{x:snapToGrid(original.x+p.x-start.x),y:snapToGrid(original.y+p.y-start.y)})}
  function end(){window.removeEventListener('pointermove',update);window.removeEventListener('pointerup',end)}
  window.addEventListener('pointermove',update);window.addEventListener('pointerup',end)
}
function syncGrid(){if(viewport.value)gridScroll.value={x:viewport.value.scrollLeft,y:viewport.value.scrollTop}}

async function showMenu(value){menu.value=value;await nextTick();clampMenu();(menuElement.value?.$el || menuElement.value)?.querySelector('button:not(:disabled)')?.focus({preventScroll:true})}
function clampMenu(){if(!menu.value || !menuElement.value)return;const box=(menuElement.value.$el || menuElement.value).getBoundingClientRect(),pad=8;menu.value={...menu.value,x:Math.max(pad,Math.min(menu.value.x,window.innerWidth-box.width-pad)),y:Math.max(pad,Math.min(menu.value.y,window.innerHeight-box.height-pad))}}
function context(event,node){event.preventDefault();event.stopPropagation();if(node)emit('select',node.id);showMenu({x:event.clientX,y:event.clientY,node:node?.id || '',position:point(event)})}
function addAtMenu(kind){emit('add',kind,menu.value.position,menu.value.connection);menu.value=null;pending.value=null;pointer.value=null}
function openToolbar(event){const bounds=flow.value.getBoundingClientRect(),button=event.currentTarget.getBoundingClientRect(),rect=area.value.getBoundingClientRect();showMenu({x:button.left,y:button.bottom+4,node:'',position:{x:Math.max(-5000,Math.min(5000,(bounds.left+180-rect.left)/zoom.value-origin)),y:Math.max(-5000,Math.min(5000,(bounds.top+200-rect.top)/zoom.value-origin))}})}
function edgeMenu(event,edge){event.preventDefault();event.stopPropagation();showMenu({x:event.clientX,y:event.clientY,edge})}

function centerGraph(){
  const view=viewport.value;if(!view)return
  const nodes=[{...props.source,height:176},...props.steps.map(node=>({...node,height:nodeHeight(node)}))]
  const minX=Math.min(...nodes.map(node=>node.x)),maxX=Math.max(...nodes.map(node=>node.x+width)),minY=Math.min(...nodes.map(node=>node.y)),maxY=Math.max(...nodes.map(node=>node.y+node.height))
  zoom.value=Math.max(.3,Math.min(1,(view.clientWidth-100)/Math.max(1,maxX-minX),(view.clientHeight-100)/Math.max(1,maxY-minY)))
  nextTick(()=>{view.scrollLeft=((minX+maxX)/2+origin)*zoom.value-view.clientWidth/2;view.scrollTop=((minY+maxY)/2+origin)*zoom.value-view.clientHeight/2;syncGrid()})
}
function ensureSelectedVisible(){
  const view=viewport.value,node=position(props.selectedId);if(!view || !node)return
  const left=(node.x+origin)*zoom.value,top=(node.y+origin)*zoom.value,right=left+width*zoom.value,bottom=top+(props.selectedId==='source'?176:nodeHeight(node))*zoom.value,padding=36
  if(left<view.scrollLeft+padding)view.scrollLeft=left-padding
  else if(right>view.scrollLeft+view.clientWidth-padding)view.scrollLeft=right-view.clientWidth+padding
  if(top<view.scrollTop+padding)view.scrollTop=top-padding
  else if(bottom>view.scrollTop+view.clientHeight-padding)view.scrollTop=bottom-view.clientHeight+padding
}
function keepViewCentered(){
  const view=viewport.value;if(!view)return
  const next={width:view.clientWidth,height:view.clientHeight}
  if(lastViewportSize){view.scrollLeft+=(lastViewportSize.width-next.width)/2;view.scrollTop+=(lastViewportSize.height-next.height)/2}
  lastViewportSize=next
  if(props.selectedId)ensureSelectedVisible()
}
function showHoverHelp(event){
  const target=event.target;if(!(target instanceof Element))return
  if(!flow.value?.contains(target) && !target.closest('.validator-inspector,.graph-menu,.graph-node-menu__flyout,.help-popover__content')){hoverHelp.value='';return}
  const item=target.closest('[data-help],button,input,textarea,select,a')
  let text=item?.getAttribute('data-help') || item?.getAttribute('title') || target.closest('.setting-field')?.getAttribute('data-help') || item?.getAttribute('aria-label') || ''
  if(!text && item?.labels?.length)text=item.labels[0].textContent.trim()
  if(!text && item?.matches('button,a'))text=item.textContent.trim().replace(/\s+/g,' ')
  hoverHelp.value=text || target.closest('[data-help]')?.getAttribute('data-help') || ''
}
watch(()=>props.selectedId,()=>{if(props.selectedId)nextTick(()=>requestAnimationFrame(ensureSelectedVisible))})
function autoOrganize(){emit('organize',Object.fromEntries(props.steps.map(node=>[node.id,nodeHeight(node)])));nextTick(centerGraph)}
function cancel(){pending.value=null;pointer.value=null;menu.value=null}
function closeMenuOutside(event){if(menu.value && !event.target.closest('.graph-menu,.graph-node-menu__flyout'))cancel()}
function onKey(event){
  if(event.key==='Escape' && menu.value){cancel();return}
  if(!['Delete','Backspace'].includes(event.key) || event.defaultPrevented || event.repeat || event.ctrlKey || event.metaKey || event.altKey || !selectedNode.value || ['result','source'].includes(selectedNode.value.kind))return
  const target=event.target
  if(target instanceof Element && target.closest('input,textarea,select,[contenteditable]:not([contenteditable="false"]),[role="dialog"]'))return
  event.preventDefault();emit('remove',selectedNode.value.id)
}
onMounted(()=>{window.addEventListener('keydown',onKey);window.addEventListener('resize',clampMenu);document.addEventListener('pointerdown',closeMenuOutside);document.addEventListener('pointerover',showHoverHelp);nextTick(()=>{if(typeof ResizeObserver!=='undefined'){nodeContentObserver=new ResizeObserver(entries=>{for(const entry of entries)measureNodeContent(entry.target.dataset.nodeContentId,entry.target)});for(const [id,element] of nodeContentElements){nodeContentObserver.observe(element);measureNodeContent(id,element)}}centerGraph();if(viewport.value && typeof ResizeObserver!=='undefined'){lastViewportSize={width:viewport.value.clientWidth,height:viewport.value.clientHeight};viewportObserver=new ResizeObserver(keepViewCentered);viewportObserver.observe(viewport.value)}})})
onBeforeUnmount(()=>{window.removeEventListener('keydown',onKey);window.removeEventListener('resize',clampMenu);document.removeEventListener('pointerdown',closeMenuOutside);document.removeEventListener('pointerover',showHoverHelp);viewportObserver?.disconnect();nodeContentObserver?.disconnect();window.removeEventListener('pointermove',wireMove);if(endPan)endPan()})
</script>
<template>
<div ref="flow" class="validator-flow" :class="{'validator-flow--testing':testState.running || Object.keys(testState.checks || {}).length > 0}" tabindex="-1" @keydown.esc="cancel" @click="menu=null">
  <WorkspacePageHeader title="Validator" :context="projectName" :help-text="hoverHelp"><template #toolbar><div class="validator-flow__toolbar"><div class="validator-flow__tools"><UiButton type="button" variant="icon" :disabled="checkCount>=20" aria-label="Add node" title="Add node" data-help="Add a check, constant, logic gate, or API node." @click.stop="openToolbar"><PlusIcon class="h-4 w-4"/></UiButton><UiButton type="button" variant="icon" :disabled="!selectedId || selectedNode?.kind==='source'" aria-label="Disconnect selected node input" title="Disconnect input" data-help="Remove all incoming connections from the selected node." @click="emit('disconnect',selectedId)"><LinkSlashIcon class="h-4 w-4"/></UiButton><UiButton type="button" variant="icon" :disabled="!selectedId || ['result','source'].includes(selectedNode?.kind)" aria-label="Delete selected node" title="Delete node" data-help="Delete the selected node and its connections. You can also press Delete." @click="emit('remove',selectedId)"><TrashIcon class="h-4 w-4"/></UiButton><UiButton type="button" variant="icon" aria-label="Auto-arrange nodes" title="Auto-arrange nodes" data-help="Arrange nodes by their connections and center the graph." @click="autoOrganize"><SquaresPlusIcon class="h-4 w-4"/></UiButton><span class="graph-toolbar-divider"/><UiButton type="button" variant="icon" aria-label="Graph library" title="Graph library" data-help="Save and reuse graphs across projects." @click="emit('graph-library')"><RectangleStackIcon class="h-4 w-4"/></UiButton><UiButton type="button" variant="icon" aria-label="Import graph" title="Import graph" data-help="Import an LLM-Tron graph file." @click="emit('import-graph')"><ArrowUpTrayIcon class="h-4 w-4"/></UiButton><UiButton type="button" variant="icon" aria-label="Export graph" title="Export graph" data-help="Download this graph as a shareable file." @click="emit('export-graph')"><ArrowDownTrayIcon class="h-4 w-4"/></UiButton><span class="graph-toolbar-divider"/><UiButton type="button" variant="icon" aria-label="Zoom out" title="Zoom out" data-help="Zoom out to see more of the graph." @click="changeZoom(zoom/1.2)"><MagnifyingGlassMinusIcon class="h-4 w-4"/></UiButton><UiButton type="button" variant="icon" aria-label="Reset zoom" data-help="Return the graph to 100% zoom." :title="`Reset zoom (${Math.round(zoom*100)}%)`" @click="changeZoom(1)"><ArrowsPointingOutIcon class="h-4 w-4"/></UiButton><UiButton type="button" variant="icon" aria-label="Zoom in" title="Zoom in" data-help="Zoom in to inspect the graph." @click="changeZoom(zoom*1.2)"><MagnifyingGlassPlusIcon class="h-4 w-4"/></UiButton></div><div class="graph-toolbar-status"><span class="graph-toolbar-hint">Middle-drag to pan · wheel to zoom</span><span role="status" data-help="Changes to your project validator save automatically." :class="{'graph-toolbar-status--error':saveState==='Not saved'}">{{ saveState }}</span></div></div></template></WorkspacePageHeader>
  <p class="sr-only" role="status">{{ pending?.from ? 'Output selected. Select a compatible input to connect, or press Escape to cancel.' : '' }}</p><div ref="viewport" tabindex="0" aria-label="Validator graph. Use the toolbar to add and arrange nodes. Select an output, then an input to connect them." :style="{backgroundSize:`${GRID_SIZE*zoom}px ${GRID_SIZE*zoom}px`,backgroundPosition:`${-gridScroll.x}px ${-gridScroll.y}px`}" class="graph-viewport" data-help="Middle-drag to pan, scroll to zoom, or right-click to add a node." :class="{'graph-viewport--panning':panning}" @pointerdown.capture="startPan" @auxclick.prevent @wheel="onWheel" @scroll="syncGrid"><div class="graph-canvas-size" :style="{width:(extent.width*zoom)+'px',height:(extent.height*zoom)+'px'}"><div ref="area" class="graph-canvas" :style="{width:extent.width+'px',height:extent.height+'px',transform:`scale(${zoom})`}" @contextmenu="context($event,null)" @click.self.stop="canvasClick">
    <svg class="graph-wires" :width="extent.width" :height="extent.height" aria-hidden="true"><template v-for="edge in edges" :key="`${edge.from}-${edge.to}-${edge.port || ''}`"><path v-if="outputPoint(edge.from,edge.when) && inputPoint(edge.to)" :d="curve(outputPoint(edge.from,edge.when),inputPoint(edge.to,edge))" :class="[`graph-wire--${edge.when}`,{'graph-wire--moving':pending?.detach?.from===edge.from && pending?.detach?.to===edge.to}]" @contextmenu="edgeMenu($event,edge)" @pointerdown="dragWire($event,edge)"/><path v-if="testState.edges?.some(item=>item.from===edge.from && item.to===edge.to && item.when===edge.when && (item.port||'')===(edge.port||'')) && outputPoint(edge.from,edge.when) && inputPoint(edge.to)" class="graph-wire--pulse" :d="curve(outputPoint(edge.from,edge.when),inputPoint(edge.to,edge))" pathLength="100"/></template><path v-if="pending?.reverseTo && pointer" class="graph-wire--preview" :d="curve(pointer,inputPoint(pending.reverseTo,pending.detach || {port:pending.port}))"/><path v-else-if="pending && pointer && outputPoint(pending.from,pending.when)" class="graph-wire--preview" :d="curve(outputPoint(pending.from,pending.when),pointer)"/></svg>
    <div class="graph-node graph-node--source" @click.stop="emit('select','source')" data-help="Model output: drag the header to move, or connect its output to a check." :class="{'graph-node--selected':selectedId==='source'}" :style="{left:(source.x+origin)+'px',top:(source.y+origin)+'px'}"><div class="graph-node__header" @pointerdown="startMove($event,{id:'source',...source})"><span>Model output</span><button class="graph-source-test__play" type="button" :disabled="testState.running" aria-label="Run sample through validator" title="Run test" @pointerdown.stop @click.stop="emit('test-play')"><PlayIcon/></button><CursorArrowRaysIcon/></div><div class="graph-source-test" @pointerdown.stop @click.stop><label :for="'validator-test-response'">Sample response</label><textarea id="validator-test-response" :value="testOutput" :disabled="testState.running" maxlength="16000" placeholder="Paste a model response…" @focus="emit('select','source')" @input="emit('test-output',$event.target.value)"/></div><span class="graph-node__out-label" style="top:79px">Output</span><button class="graph-port graph-port--out" style="top:88px" data-output="source" data-when="always" data-help="Connect the model response to the first check." aria-label="Connect model output" @focus="emit('select','source')" @pointerdown="begin($event,'source','always')" @click.stop="pending={from:'source',when:'always'}"/></div>
    <div v-for="node in steps" :key="node.id" class="graph-node" :data-help="validatorNodes[node.kind]?.summary" :class="{'graph-node--selected':selectedId===node.id,'graph-node--running':testState.node===node.id,'graph-node--typed':!!valuePorts(node)}" :style="{left:(node.x+origin)+'px',top:(node.y+origin)+'px',height:nodeHeight(node)+'px'}" @click.stop="emit('select',node.id)" @contextmenu="context($event,node)">
      <div class="graph-node__header" :data-test-status="testState.checks?.[node.id]?.status || null" :data-help="`${validatorNodes[node.kind]?.summary} Drag the header to move this node.`" @pointerdown="startMove($event,node)"><span>{{ nodeLabel(node) }}</span><span v-if="testState.checks?.[node.id]" class="graph-node__test-status" :class="`graph-node__test-status--${testState.checks[node.id].status}`">{{ testState.checks[node.id].status }}</span><CursorArrowRaysIcon/></div>
      <div :ref="element=>setNodeContent(node.id,element)" :data-node-content-id="node.id" class="graph-node__content" @pointerdown.stop>
        <strong class="graph-node__name">{{ node.name || 'Untitled node' }}</strong>
        <ValidatorValueFields v-if="valueNodeKinds.includes(node.kind)" :node="node" @update="(key,value)=>edit(node,key,value)"/>
        <template v-else-if="['required','type','nonempty'].includes(node.kind)"><label class="graph-node__field"><span>Field path</span><input :value="node.path" :aria-label="`${node.name} field path`" placeholder="items.0.name" maxlength="200" @focus="emit('select',node.id)" @input="edit(node,'path',$event.target.value)"/></label><label v-if="node.kind==='type'" class="graph-node__field"><span>Type</span><select :value="node.value_type" :aria-label="`${node.name} expected type`" @focus="emit('select',node.id)" @change="edit(node,'value_type',$event.target.value)"><option v-for="type in ['string','number','boolean','object','array','null']" :key="type">{{ type }}</option></select></label></template>
        <template v-else-if="node.kind==='regex'"><label class="graph-node__field"><span>Pattern</span><input :value="node.pattern" :aria-label="`${node.name} pattern`" placeholder="e.g. summary" maxlength="512" @focus="emit('select',node.id)" @input="edit(node,'pattern',$event.target.value)"/></label><label class="graph-node__field"><span>Flags</span><input :value="node.flags" :aria-label="`${node.name} flags`" placeholder="i, m, s, u" maxlength="4" @focus="emit('select',node.id)" @input="edit(node,'flags',$event.target.value)"/></label></template>
        <label v-else-if="node.kind==='string'" class="graph-node__field"><span>Text</span><textarea :value="node.constant" :aria-label="`${node.name} text`" maxlength="2000" rows="3" @focus="emit('select',node.id)" @input="edit(node,'constant',$event.target.value)"></textarea></label>
        <label v-else-if="node.kind==='list'" class="graph-node__field"><span>List items (JSON)</span><textarea :value="node.constant" :aria-label="`${node.name} list items`" placeholder='["first", "second"]' maxlength="2000" rows="3" @focus="emit('select',node.id)" @input="edit(node,'constant',$event.target.value)"></textarea></label>
        <label v-else-if="node.kind==='number'" class="graph-node__field"><span>Number</span><input :value="node.constant" :aria-label="`${node.name} number`" inputmode="decimal" maxlength="2000" @focus="emit('select',node.id)" @input="edit(node,'constant',$event.target.value)"/></label>
        <label v-else-if="node.kind==='boolean'" class="graph-node__field"><span>Value</span><select :value="String(node.constant)" :aria-label="`${node.name} value`" @focus="emit('select',node.id)" @change="edit(node,'constant',$event.target.value==='true')"><option value="true">True</option><option value="false">False</option></select></label>
        <template v-else-if="node.kind==='number_math'"><label class="graph-node__field"><span>Operation</span><select :value="node.math_operation" :aria-label="`${node.name} operation`" @focus="emit('select',node.id)" @change="edit(node,'math_operation',$event.target.value)"><optgroup v-for="group in mathOperationGroups" :key="group.label" :label="group.label"><option v-for="[key,operation] in group.items" :key="key" :value="key">{{ operation.label }}</option></optgroup></select></label><label v-if="mathOperations[node.math_operation]?.operand" class="graph-node__field"><span>Second input</span><select :value="node.math_input || 'fixed'" :aria-label="`${node.name} operand source`" @focus="emit('select',node.id)" @change="edit(node,'math_input',$event.target.value)"><option value="fixed">Fixed number</option><option value="connected">Connected number</option></select></label><label v-if="mathOperations[node.math_operation]?.operand && (node.math_input || 'fixed')==='fixed'" class="graph-node__field"><span>Operand</span><input :value="node.math_operand" :aria-label="`${node.name} operand`" maxlength="40" inputmode="decimal" @focus="emit('select',node.id)" @input="edit(node,'math_operand',$event.target.value)"/></label></template>
        <template v-else-if="node.kind==='number_compare'"><label class="graph-node__field"><span>Compare</span><select :value="node.number_operator" :aria-label="`${node.name} operator`" @focus="emit('select',node.id)" @change="edit(node,'number_operator',$event.target.value)"><option value="gte">At least (≥)</option><option value="gt">Greater than (&gt;)</option><option value="lte">At most (≤)</option><option value="lt">Less than (&lt;)</option><option value="eq">Equal (=)</option><option value="neq">Not equal (≠)</option></select></label><label class="graph-node__field"><span>Value</span><input :value="node.number_target" :aria-label="`${node.name} comparison value`" maxlength="40" inputmode="decimal" @focus="emit('select',node.id)" @input="edit(node,'number_target',$event.target.value)"/></label></template>
        <template v-else-if="['number_range','number_clamp'].includes(node.kind)"><label class="graph-node__field"><span>Minimum</span><input :value="node.number_min" :aria-label="`${node.name} minimum`" maxlength="40" inputmode="decimal" @focus="emit('select',node.id)" @input="edit(node,'number_min',$event.target.value)"/></label><label class="graph-node__field"><span>Maximum</span><input :value="node.number_max" :aria-label="`${node.name} maximum`" maxlength="40" inputmode="decimal" @focus="emit('select',node.id)" @input="edit(node,'number_max',$event.target.value)"/></label></template>
        <template v-else-if="['embedding','cross_encoder'].includes(node.kind)"><label class="graph-node__field"><span>Endpoint</span><input :value="node.score_url" :aria-label="`${node.name} endpoint`" maxlength="2000" @focus="emit('select',node.id)" @input="edit(node,'score_url',$event.target.value)"/></label><label class="graph-node__field"><span>{{ node.kind==='embedding' && embeddingMetrics[node.score_metric || 'cosine']?.lower ? 'Maximum' : 'Minimum' }}</span><input :value="node.score_threshold" :aria-label="`${node.name} threshold`" inputmode="decimal" placeholder="Score only" maxlength="40" @focus="emit('select',node.id)" @input="edit(node,'score_threshold',$event.target.value)"/></label></template>
        <template v-else-if="node.kind==='api'"><label class="graph-node__field"><span>URL</span><input :value="node.api_url" :aria-label="`${node.name} URL`" placeholder="http://localhost:11434" maxlength="2000" @focus="emit('select',node.id)" @input="edit(node,'api_url',$event.target.value)"/></label><label v-if="presetFor(node)" class="graph-node__field"><span>Model</span><input :value="readPresetFields(node).model" :disabled="!readPresetFields(node).modelEditable" :aria-label="`${node.name} model`" placeholder="Model name" maxlength="256" @focus="emit('select',node.id)" @input="editPreset(node,'model',$event.target.value)"/></label><label v-else class="graph-node__field"><span>Method</span><select :value="node.api_method" :aria-label="`${node.name} method`" @focus="emit('select',node.id)" @change="edit(node,'api_method',$event.target.value)"><option>POST</option><option>GET</option></select></label></template>
        <label v-else-if="node.kind==='expression'" class="graph-node__field"><span>Expression</span><textarea :value="node.expression" :aria-label="`${node.name} expression`" placeholder="text.length > 100" maxlength="2000" rows="3" @focus="emit('select',node.id)" @input="edit(node,'expression',$event.target.value)"></textarea></label>
        <label v-else-if="node.kind==='result'" class="graph-node__field"><span>Combine checks</span><select :value="node.result_operation || 'all'" aria-label="Validation result operation" @focus="emit('select',node.id)" @change="edit(node,'result_operation',$event.target.value)"><option value="all">All (AND)</option><option value="any">Any (OR)</option></select></label>
        <small v-else>{{ validatorNodes[node.kind]?.summary }}</small>
      </div>
      <template v-for="(port,index) in inputPorts(node)" :key="port.id"><span v-if="valuePorts(node)" class="graph-node__port-label" :style="{top:(inputY(node.id,index)-7)+'px'}" :title="`${port.label}: ${port.type}`">{{ port.label }}</span><button class="graph-port graph-port--in" :class="`graph-port--type-${port.type}`" :style="{top:inputY(node.id,index)+'px'}" :data-input="node.id" :data-port="valuePorts(node)?port.id:null" :data-help="`${port.label} (${port.type}): connect a compatible output, or drag to disconnect.`" :aria-label="`${port.edge ? 'Rewire' : 'Connect'} ${port.label} (${port.type}) of ${node.name}`" @focus="emit('select',node.id)" @pointerdown="beginInput($event,node.id,port.edge,valuePorts(node)?port.id:null)" @click.stop="connectInput(node.id,valuePorts(node)?port.id:null)"/></template>
      <template v-for="[when,top,label] in outputPorts(node)" :key="when"><span v-if="node.kind!=='result'" class="graph-node__out-label" :style="{top:(top-9)+'px'}">{{ label }}</span><button v-if="node.kind!=='result'" class="graph-port graph-port--out" :class="[`graph-port--${when}`,`graph-port--type-${when==='always' ? valueOutputType(node) : 'boolean'}`,{'graph-port--stale':numericOnly(node) && when!=='always'}]" :style="{top:top+'px'}" :data-output="node.id" :data-when="when" :data-help="numericOnly(node) && when!=='always' ? (['number_math','number_clamp'].includes(node.kind) ? 'Math nodes output a numeric value; remove this connection.' : 'This old connection needs a threshold. Remove it or set a threshold.') : when==='always' && ['embedding','cross_encoder'].includes(node.kind) ? 'Pass the numeric score onwards; errors and skipped results remain visible.' : when==='always' ? 'Continue regardless of the check result.' : when==='pass' ? 'Continue when this check passes.' : 'Continue when this check fails.'" :aria-label="`Connect ${label} output of ${node.name}`" @focus="emit('select',node.id)" @pointerdown="begin($event,node.id,when)" @click.stop="pending={from:node.id,when}"/></template>
    </div>
  </div></div></div>
  <Teleport to="body"><UiContextMenu v-if="menu" ref="menuElement" class="graph-menu" :title="menu.node ? (steps.find(step=>step.id===menu.node)?.name || 'Node') : menu.edge ? 'Connection' : 'Add a node'" :style="{left:menu.x+'px',top:menu.y+'px'}" @click.stop><template v-if="menu.node"><UiContextMenuItem data-help="Remove every incoming connection from this node." @click="emit('disconnect',menu.node);menu=null"><LinkSlashIcon class="h-4 w-4"/> Disconnect inputs</UiContextMenuItem><UiContextMenuItem v-if="steps.find(step=>step.id===menu.node)?.kind!=='result'" danger data-help="Delete this node and its connections." @click="emit('remove',menu.node);menu=null"><TrashIcon class="h-4 w-4"/> Delete node</UiContextMenuItem></template><template v-else-if="menu.edge"><UiContextMenuItem data-help="Remove this connection." @click="emit('disconnect-edge',menu.edge.from,menu.edge.to,menu.edge.port);menu=null"><LinkSlashIcon class="h-4 w-4"/> Remove connection</UiContextMenuItem></template><GraphNodeMenu v-else :disabled="checkCount>=20" @add="addAtMenu"/></UiContextMenu></Teleport>
  <p class="validator-flow__note">{{ pending ? 'Choose an input socket to complete the connection. Press Esc to cancel.' : 'Right-click the canvas or a node for more actions. Logic gates combine multiple checks; outputs can branch. Always runs after any outcome; pass and fail routes only match their result.' }}</p>
</div>
</template>
