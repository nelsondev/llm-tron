<script setup>
import { computed, ref, defineAsyncComponent } from 'vue'
import UiAccordion from './ui/UiAccordion.vue'
const FormattedValue = defineAsyncComponent(() => import('./FormattedValue.vue'))
const props = defineProps({ result: { type: Object, required: true } })
const differencesOnly = ref(false), expanded = ref([])
const examples = computed(() => props.result.examples || [])
const matches = (value, reference) => typeof value?.output === 'string' && typeof reference === 'string' && value.output.trim().toLowerCase() === reference.trim().toLowerCase()
const visible = computed(() => differencesOnly.value ? examples.value.filter(item => !matches(item, item.reference) || !matches(item.base, item.reference)) : examples.value)
const sides = computed(() => [
  { key:'base', name:'Starting model', eyebrow:'BEFORE TRAINING', exact:props.result.base_aggregate.exact_match, insensitive:examples.value.filter(item => matches(item.base,item.reference)).length },
  { key:'adapter', name:'Trained adapter', eyebrow:'AFTER TRAINING', exact:props.result.aggregate.exact_match, insensitive:examples.value.filter(item => matches(item,item.reference)).length },
])
const percent = (count) => examples.value.length ? `${Math.round(100 * count / examples.value.length)}%` : '—'
</script>

<template>
  <div class="training-comparison">
    <div class="training-comparison__intro"><div><p class="eyebrow">VALIDATION COMPARISON</p><h3>Before and after training</h3><p>Both models answered the same {{ examples.length }} validation examples with the same prompt.</p></div></div>
    <p class="training-comparison__note">Matching the reference is a useful signal, not a complete measure of quality. Different wording can still be correct; review the outputs below.</p>
    <div class="training-comparison__summary"><section v-for="side in sides" :key="side.key" class="training-comparison__summary-card" :class="`training-comparison__summary-card--${side.key}`"><div class="training-comparison__heading"><p class="eyebrow">{{ side.eyebrow }}</p><h4>{{ side.name }}</h4></div><dl><div><dt>Exact match</dt><dd>{{ percent(side.exact) }} ({{ side.exact }}/{{ examples.length }})</dd></div><div><dt>Ignoring case</dt><dd>{{ percent(side.insensitive) }} ({{ side.insensitive }}/{{ examples.length }})</dd></div></dl></section></div>
    <section class="training-comparison__examples"><div class="training-comparison__examples-header"><div><h4>Example outputs</h4><p>Compare both responses with the reference.</p></div><label class="training-comparison__filter"><input v-model="differencesOnly" type="checkbox"/> Differences only</label></div><p v-if="!visible.length" class="training-comparison__empty">No examples to show.</p><UiAccordion v-for="item in visible" :key="item.example_id" :title="`Example #${item.example_id}`" :description="`Base: ${matches(item.base,item.reference) ? 'matches' : 'differs'} · Adapter: ${matches(item,item.reference) ? 'matches' : 'differs'}`" @toggle="$event.target.open ? expanded.push(item.example_id) : expanded=expanded.filter(id=>id!==item.example_id)"><template v-if="expanded.includes(item.example_id)"><div v-for="field in ['input','reference']" :key="field" class="training-comparison__value mt-3"><div class="training-comparison__value-header">{{ field }}</div><div class="training-comparison__value-body"><FormattedValue :value="item[field] ?? ''"/></div></div><div class="training-comparison__outputs mt-3"><div v-for="side in sides" :key="side.key" class="training-comparison__value" :class="`training-comparison__value--${side.key}`"><div class="training-comparison__value-header"><span>{{ side.name }}</span><span v-if="(side.key==='base' ? item.base : item).generation_limit_reached">Generation limit reached</span><span v-else>{{ matches(side.key==='base' ? item.base : item,item.reference) ? 'Matches' : 'Differs' }}</span></div><div class="training-comparison__value-body"><FormattedValue :value="(side.key==='base' ? item.base : item).output ?? ''"/></div></div></div></template></UiAccordion></section>
  </div>
</template>
