<script setup>
import { computed } from 'vue'
import { valueOptions } from './validator-values.js'
const props=defineProps({node:{type:Object,required:true}})
const emit=defineEmits(['update'])
const options=computed(()=>valueOptions[props.node.kind])
const set=(key,event)=>emit('update',key,event.target.value)
</script>
<template>
<div class="value-node-fields">
  <label v-if="options" class="graph-node__field"><span>{{ options.label }}</span><select :value="node.kind==='example_value'?node.value_field:node.value_operation" :aria-label="`${node.name} ${options.label}`" @change="set(node.kind==='example_value'?'value_field':'value_operation',$event)"><option v-for="(label,key) in options.options" :key="key" :value="key">{{ label }}</option></select></label>
  <label v-if="node.kind==='json_get'" class="graph-node__field"><span>Field path</span><input :value="node.value_path" :aria-label="`${node.name} field path`" placeholder="items.0.name" maxlength="200" @input="set('value_path',$event)"/></label>
  <template v-if="node.kind==='text_op'">
    <label v-if="['split','join','replace','substring'].includes(node.value_operation)" class="graph-node__field"><span>{{ node.value_operation==='substring'?'Start index':node.value_operation==='replace'?'Find':'Separator' }}</span><input :value="node.value_arg" :aria-label="`${node.name} first setting`" :placeholder="node.value_operation==='substring'?'0':'Text'" maxlength="2000" @input="set('value_arg',$event)"/></label>
    <label v-if="['replace','substring'].includes(node.value_operation)" class="graph-node__field"><span>{{ node.value_operation==='substring'?'End index (optional)':'Replace with' }}</span><input :value="node.value_arg2" :aria-label="`${node.name} second setting`" maxlength="2000" @input="set('value_arg2',$event)"/></label>
  </template>
  <label v-if="node.kind==='collection_op' && ['all','any'].includes(node.value_operation)" class="graph-node__field"><span>Each item</span><select :value="node.value_predicate" :aria-label="`${node.name} item condition`" @change="set('value_predicate',$event)"><option value="nonempty">Is nonempty</option><option value="equals">Equals value</option><option value="contains">Contains text</option></select></label>
  <p v-if="node.kind==='surface_similarity'" class="value-node-fields__hint">Surface-level only; this does not measure meaning.</p>
  <p v-if="node.kind==='choose'" class="value-node-fields__hint">Both value branches may run; the condition selects the result.</p>
</div>
</template>
