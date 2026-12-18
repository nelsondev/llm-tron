<script setup>
import { onMounted, ref } from 'vue'
import { ArrowDownTrayIcon, ArrowUpOnSquareIcon, PencilSquareIcon, TrashIcon, ArrowPathIcon } from '@heroicons/vue/24/outline'
import StandardDialog from './StandardDialog.vue'
import ConfirmRemoval from './ui/ConfirmRemoval.vue'
import { downloadGraphFile } from './validator-file.js'
const props=defineProps({api:{type:Function,required:true},definition:{type:Object,required:true}})
const emit=defineEmits(['close','load'])
const entries=ref([]),name=ref(''),busy=ref(false),loading=ref(true),error=ref(''),mode=ref('list'),selected=ref(null),deleteTarget=ref(null)
async function refresh(){loading.value=true;error.value='';try{entries.value=(await props.api('/validator-library')).graphs}catch(e){error.value=e.message}finally{loading.value=false}}
async function save(){if(!name.value.trim()||busy.value)return;busy.value=true;error.value='';try{await props.api('/validator-library',{method:'POST',body:JSON.stringify({name:name.value,definition:props.definition})});name.value='';await refresh()}catch(e){error.value=e.message}finally{busy.value=false}}
async function load(entry){if(busy.value)return;busy.value=true;error.value='';try{const graph=await props.api(`/validator-library/${entry.id}`);emit('load',{definition:graph.definition,label:graph.name})}catch(e){error.value=e.message}finally{busy.value=false}}
async function exportEntry(entry){if(busy.value)return;busy.value=true;error.value='';try{const graph=await props.api(`/validator-library/${entry.id}`);downloadGraphFile(graph.definition,graph.name)}catch(e){error.value=e.message}finally{busy.value=false}}
function begin(action,entry){selected.value=entry;name.value=entry.name;error.value='';mode.value=action}
async function apply(){if(!name.value.trim()||busy.value)return;busy.value=true;error.value='';try{let definition=props.definition;if(mode.value==='rename'){const graph=await props.api(`/validator-library/${selected.value.id}`);if(graph.revision!==selected.value.revision)throw Error('This saved graph changed elsewhere. Refresh and try again.');definition=graph.definition}await props.api(`/validator-library/${selected.value.id}`,{method:'PUT',body:JSON.stringify({name:name.value,definition,revision:selected.value.revision})});mode.value='list';name.value='';await refresh()}catch(e){error.value=e.message}finally{busy.value=false}}
async function remove(){const entry=deleteTarget.value;deleteTarget.value=null;busy.value=true;error.value='';try{await props.api(`/validator-library/${entry.id}`,{method:'DELETE',body:JSON.stringify({revision:entry.revision})});await refresh()}catch(e){error.value=e.message}finally{busy.value=false}}
onMounted(refresh)
</script>
<template>
<ConfirmRemoval v-if="deleteTarget" :name="deleteTarget.name" description="Remove this graph from the shared library? Project validators and exported files will remain available." @confirm="remove" @cancel="deleteTarget=null"/>
<StandardDialog v-else title="Graph library" eyebrow="Shared workspace" wide @close="emit('close')">
  <div v-if="mode==='list'" class="graph-library">
    <p class="graph-library__intro">Save reusable snapshots for everyone in this LLM-Tron workspace. Loading a graph copies it into your project; later edits are independent.</p>
    <div class="graph-library__save"><label class="label">Save the current graph<input v-model="name" class="field" maxlength="100" placeholder="Give this graph a name" @keydown.enter.prevent="save"/></label><button type="button" class="btn-primary" :disabled="busy || !name.trim()" @click="save">Save to library</button></div>
    <p class="graph-library__hint">Graph files and library snapshots contain node settings, including API URLs and request bodies. Avoid placing secrets there.</p>
    <div class="graph-library__heading"><h3>Saved graphs <span>{{ entries.length }}</span></h3><button type="button" class="icon-control" title="Refresh library" aria-label="Refresh library" :disabled="busy" @click="refresh"><ArrowPathIcon class="h-4 w-4"/></button></div>
    <p v-if="loading" class="graph-library__hint" role="status">Loading saved graphs…</p><p v-else-if="!entries.length && !error" class="graph-library__empty">No saved graphs yet. Save the current graph to reuse it in another project.</p>
    <div v-else class="graph-library__list"><div v-for="entry in entries" :key="entry.id" class="graph-library__row"><div class="graph-library__identity"><strong>{{ entry.name }}</strong><span>Revision {{ entry.revision }} · Updated {{ entry.updated_at }} UTC</span></div><div class="graph-library__actions"><button type="button" class="btn-secondary" :disabled="busy" @click="load(entry)">Use graph</button><button type="button" class="icon-control" :disabled="busy" :title="`Update ${entry.name} from current graph`" :aria-label="`Update ${entry.name} from current graph`" @click="begin('update',entry)"><ArrowUpOnSquareIcon class="h-4 w-4"/></button><button type="button" class="icon-control" :disabled="busy" :title="`Rename ${entry.name}`" :aria-label="`Rename ${entry.name}`" @click="begin('rename',entry)"><PencilSquareIcon class="h-4 w-4"/></button><button type="button" class="icon-control" :disabled="busy" :title="`Export ${entry.name}`" :aria-label="`Export ${entry.name}`" @click="exportEntry(entry)"><ArrowDownTrayIcon class="h-4 w-4"/></button><button type="button" class="icon-control graph-library__delete" :disabled="busy" :title="`Delete ${entry.name}`" :aria-label="`Delete ${entry.name}`" @click="deleteTarget=entry"><TrashIcon class="h-4 w-4"/></button></div></div></div>
    <p v-if="entries.length===500" class="graph-library__hint">Showing the 500 most recently updated graphs.</p>
  </div>
  <div v-else class="graph-library__edit"><p>{{ mode==='update' ? 'Replace this saved graph with a snapshot of the current project graph. Other projects using a copy will not change.' : 'Change the name without changing the saved graph.' }}</p><label class="label">Graph name<input v-model="name" class="field" maxlength="100" @keydown.enter.prevent="apply"/></label></div>
  <p v-if="error" class="validator-inspector__warning mt-3" role="alert">{{ error }}</p>
  <template #actions><template v-if="mode==='list'"><button type="button" class="btn-secondary" @click="emit('close')">Close</button></template><template v-else><button type="button" class="btn-secondary" :disabled="busy" @click="mode='list';name='';error=''">Cancel</button><button type="button" class="btn-primary" :disabled="busy || !name.trim()" @click="apply">{{ mode==='update' ? 'Update saved graph' : 'Rename graph' }}</button></template></template>
</StandardDialog>
</template>
