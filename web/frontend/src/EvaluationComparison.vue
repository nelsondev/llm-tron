<script setup>
import { defineAsyncComponent, ref } from 'vue'
import UiAccordion from './ui/UiAccordion.vue'
const FormattedValue=defineAsyncComponent(()=>import('./FormattedValue.vue'))
defineProps({result:{type:Object,required:true}})
const expanded=ref([])
</script>
<template>
  <div class="training-comparison">
    <div class="training-comparison__intro"><div><p class="eyebrow">MODEL COMPARISON</p><h3>Starting model and adapter</h3><p>Both models answered the same {{ result.examples.length }} validation examples with the same prompt.</p></div></div>
    <section class="training-comparison__examples"><div class="training-comparison__examples-header"><div><h4>Example outputs</h4><p>Review the responses and apply validators below.</p></div></div><UiAccordion v-for="item in result.examples" :key="item.example_id" :title="`Example #${item.example_id}`" @toggle="$event.target.open ? expanded.push(item.example_id) : expanded=expanded.filter(id=>id!==item.example_id)"><template v-if="expanded.includes(item.example_id)"><div v-for="field in ['input','reference']" :key="field" class="training-comparison__value mt-3"><div class="training-comparison__value-header">{{ field }}</div><div class="training-comparison__value-body"><FormattedValue :value="item[field] ?? ''"/></div></div><div class="training-comparison__outputs mt-3"><div v-for="side in ['base','adapter']" :key="side" class="training-comparison__value" :class="`training-comparison__value--${side}`"><div class="training-comparison__value-header"><span>{{ side==='base' ? 'Starting model' : 'Trained adapter' }}</span><span v-if="(side==='base' ? item.base : item)?.generation_limit_reached">Generation limit reached</span></div><div class="training-comparison__value-body"><FormattedValue :value="(side==='base' ? item.base : item)?.output ?? ''"/></div></div></div></template></UiAccordion></section>
  </div>
</template>
