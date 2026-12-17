<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import StandardDialog from './StandardDialog.vue'
import UiButton from './ui/UiButton.vue'

const props=defineProps({projectId:[String,Number], api:Function, confirmRemoval:Function})
const emit=defineEmits(['close','removed'])
const imports=ref([]), scope=ref('import'), selectedImport=ref(''), search=ref('')
const preview=ref(null), loading=ref(false), deleting=ref(false), error=ref(''), importsLoading=ref(true)
let timer, generation=0, closed=false
const selection=computed(()=>({scope:scope.value,import_id:scope.value==='import' && selectedImport.value ? Number(selectedImport.value) : null,search:scope.value==='search' ? search.value.trim() : ''}))
const valid=computed(()=>scope.value==='all' || (scope.value==='import' && !!selectedImport.value) || (scope.value==='search' && !!search.value.trim()))
function close(){if(!deleting.value)emit('close')}
async function loadPreview(){
  const token=++generation;preview.value=null;error.value=''
  if(!valid.value){loading.value=false;return}
  loading.value=true
  try{const result=await props.api(`/projects/${props.projectId}/examples/cleanup`,{method:'POST',body:JSON.stringify({...selection.value,preview:true})});if(!closed && token===generation)preview.value=result}
  catch(e){if(!closed && token===generation)error.value=e.message}
  finally{if(!closed && token===generation)loading.value=false}
}
watch(selection,()=>{generation++;preview.value=null;error.value='';loading.value=valid.value;clearTimeout(timer);timer=setTimeout(loadPreview,250)})
async function remove(){
  const selected=preview.value, current={...selection.value}
  if(!selected?.count || loading.value || deleting.value)return
  const target=current.scope==='import' ? `import “${imports.value.find(i=>i.id===current.import_id)?.filename || current.import_id}”` : current.scope==='search' ? `search “${current.search}”` : 'all working examples'
  if(!await props.confirmRemoval(`DELETE ${selected.count} EXAMPLES`,`Permanently remove ${selected.count} working examples from ${target}. ${selected.snapshots} existing dataset snapshot(s), their training data, and original import records are retained.`))return
  if(closed || !preview.value || selected.token!==preview.value.token || JSON.stringify(current)!==JSON.stringify(selection.value))return
  deleting.value=true;error.value=''
  try{const result=await props.api(`/projects/${props.projectId}/examples/cleanup`,{method:'POST',body:JSON.stringify({...current,preview:false,token:selected.token})});emit('removed',result.deleted)}
  catch(e){error.value=e.message;preview.value=null}
  finally{deleting.value=false}
}
onMounted(async()=>{try{const result=await props.api(`/projects/${props.projectId}/imports`);if(closed)return;imports.value=result.imports.filter(i=>i.working_count>0);if(imports.value.length)selectedImport.value=String(imports.value[0].id);else scope.value='search'}catch(e){if(!closed)error.value=e.message}finally{importsLoading.value=false}})
onBeforeUnmount(()=>{closed=true;generation++;clearTimeout(timer)})
</script>

<template>
<StandardDialog title="Clean up examples" eyebrow="Working examples" wide @close="close">
  <div class="space-y-4">
    <p class="text-sm leading-relaxed text-[#aaa3b3]">Remove a bad import or a group of matching working examples. Preview the selection before confirming.</p>
    <div class="grid gap-3 sm:grid-cols-2"><label class="label">Choose what to remove<select v-model="scope" class="field"><option value="import">Examples from an import</option><option value="search">Examples matching text</option><option value="all">All working examples</option></select></label>
      <label v-if="scope==='import'" class="label">Import<select v-model="selectedImport" class="field" :disabled="importsLoading"><option value="">{{ importsLoading ? 'Loading imports…' : 'Choose an import' }}</option><option v-for="item in imports" :key="item.id" :value="String(item.id)">{{ item.filename }} · {{ item.working_count }} examples · {{ item.created_at }}</option></select></label>
      <label v-else-if="scope==='search'" class="label">Search text<input v-model="search" class="field" maxlength="200" placeholder="Input, output, source ID or example ID"/></label></div>
    <p class="rounded-lg border border-[#51483b] bg-[#28232a] p-3 text-xs leading-relaxed text-[#d8bf9d]">Only working examples are removed. Existing dataset snapshots and their training data stay unchanged. Original import files remain stored.</p>
    <p v-if="scope==='import' && !importsLoading && !imports.length" class="text-xs text-[#aaa3b3]">No imports with working examples remain. Choose search or all working examples instead.</p>
    <p v-if="loading" role="status" class="text-xs text-[#aaa3b3]">Preparing preview…</p><p v-if="error" role="alert" class="text-xs text-red-300">{{ error }} <button class="underline" type="button" @click="loadPreview">Refresh preview</button></p>
    <div v-if="preview" class="rounded-xl border border-line bg-[#171820] p-4"><div class="flex flex-wrap items-center justify-between gap-2"><h3 class="text-sm font-semibold">{{ preview.count.toLocaleString() }} {{ preview.count===1 ? 'example' : 'examples' }} selected</h3><span class="text-xs text-[#aaa3b3]">{{ preview.snapshots }} saved {{ preview.snapshots===1 ? 'snapshot' : 'snapshots' }} retain copies</span></div><p v-if="preview.examples.length" class="mt-2 text-xs text-[#aaa3b3]">Previewing the first {{ preview.examples.length }}.</p><div v-for="item in preview.examples" :key="item.id" class="mt-3 border-t border-line pt-3 text-xs"><p class="font-semibold text-[#c6bfcd]">Example #{{ item.id }}</p><p class="mt-1 whitespace-pre-wrap break-words text-[#a7a0b0]">{{ item.input }}<span v-if="item.input.length===240">…</span></p><p class="mt-1 whitespace-pre-wrap break-words text-[#8fc9e8]">{{ item.output }}<span v-if="item.output.length===240">…</span></p></div></div>
  </div>
  <template #actions><UiButton variant="secondary" :disabled="deleting" @click="close">Cancel</UiButton><button type="button" class="btn-danger" :disabled="deleting || loading || !preview?.count" @click="remove">{{ deleting ? 'Removing…' : `Remove ${preview?.count || 0} examples` }}</button></template>
</StandardDialog>
</template>
