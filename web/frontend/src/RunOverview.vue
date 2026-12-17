<script setup>
import { computed, defineAsyncComponent } from 'vue'
import UiAccordion from './ui/UiAccordion.vue'
const RunLossChart=defineAsyncComponent(()=>import('./RunLossChart.vue'))
const props=defineProps({detail:{type:Object,required:true}, eventText:{type:Function,required:true}})
const config=computed(()=>{try{return typeof props.detail.run.config==='string'?JSON.parse(props.detail.run.config):props.detail.run.config||{}}catch{return {}}})
const parsed=computed(()=>props.detail.events.flatMap(event=>{try{const value=JSON.parse(event.message);return value&&typeof value==='object'?[{...value,event_record:event}]:[]}catch{return []}}))
const steps=computed(()=>parsed.value.filter(e=>Number.isFinite(e.step)))
const lastStep=computed(()=>steps.value.at(-1)?.step ?? null)
const trainLoss=computed(()=>parsed.value.filter(e=>Number.isFinite(e.loss)).at(-1)?.loss ?? null)
const validLoss=computed(()=>parsed.value.filter(e=>Number.isFinite(e.validation_loss)).at(-1)?.validation_loss ?? null)
const bestLoss=computed(()=>{const values=parsed.value.map(e=>e.validation_loss).filter(Number.isFinite);return values.length?Math.min(...values):null})
const milestones=computed(()=>props.detail.events.filter(e=>{try{const v=JSON.parse(e.message);return ['early_stopping','batch_size_reduced','attention_implementation','sequence_selected','gpu_memory_limit','over_limit','checkpoint'].includes(v.event)}catch{return e.kind==='state'}}).slice(-8).reverse())
const shownStatus=computed(()=>props.detail.run.pause_requested?(props.detail.run.pause_acknowledged?'Paused':'Pausing'):props.detail.run.status)
const fmt=value=>value==null?'—':Number(value).toFixed(4)
</script>
<template>
<div class="run-overview">
  <div class="run-overview__hero"><div><p class="eyebrow">TRAINING RUN</p><h3>{{ detail.run.name }}</h3><p>{{ detail.run.base_model }} · Dataset #{{ detail.run.version_id }}</p></div><span class="run-overview__status">{{ shownStatus }}</span></div>
  <div class="run-overview__metrics"><div><span>Steps recorded</span><strong>{{ lastStep ?? '—' }}<small v-if="config.steps"> / {{ config.steps }}</small></strong></div><div><span>Latest training loss</span><strong>{{ fmt(trainLoss) }}</strong></div><div><span>Latest validation</span><strong>{{ fmt(validLoss) }}</strong></div><div><span>Best shown validation</span><strong>{{ fmt(bestLoss) }}</strong></div></div>
  <section class="run-overview__section"><div class="run-overview__section-title"><div><h4>Loss over time</h4><p>Lower validation loss can indicate improvement; inspect actual outputs too.</p></div></div><RunLossChart :events="detail.events"/></section>
  <section class="run-overview__section"><div class="run-overview__section-title"><div><h4>Training setup</h4><p>The settings recorded when this run was created.</p></div></div><dl class="run-overview__facts"><div><dt>Model</dt><dd>{{ detail.run.base_model }}</dd></div><div><dt>Revision</dt><dd>{{ config.model_revision || 'Not recorded' }}</dd></div><div><dt>Learning rate</dt><dd>{{ config.learning_rate ?? '—' }}</dd></div><div><dt>LoRA rank / alpha</dt><dd>{{ config.lora_rank ?? '—' }} / {{ config.lora_alpha ?? '—' }}</dd></div><div><dt>Batch / accumulation</dt><dd>{{ config.batch_size ?? '—' }} / {{ config.gradient_accumulation_steps ?? '—' }}</dd></div><div><dt>Sequence limit</dt><dd>{{ config.auto_sequence_length ? 'Automatic · up to ' : '' }}{{ config.max_seq_length ?? '—' }}</dd></div></dl></section>
  <section class="run-overview__section"><div class="run-overview__section-title"><div><h4>Key events</h4><p>Recent changes and checkpoints reported by the worker.</p></div></div><div v-if="milestones.length" class="run-overview__timeline"><div v-for="event in milestones" :key="event.id"><span class="run-overview__dot"></span><div><p>{{ eventText(event) }}</p><small>{{ event.created_at }}</small></div></div></div><p v-else class="text-xs text-[#aaa3b3]">No key events recorded yet.</p></section>
  <UiAccordion title="Full recent activity" description="Up to 200 of the latest recorded events"><div class="max-h-64 overflow-auto rounded-lg bg-[#111018] p-3 font-mono text-xs leading-relaxed text-[#c6bfcd]"><p v-if="!detail.events.length" class="text-[#8a8295]">No events yet.</p><p v-for="event in detail.events" :key="event.id" class="whitespace-pre-wrap break-all">{{ eventText(event) }}</p></div></UiAccordion>
  <UiAccordion title="Configuration and provenance" description="View all recorded settings"><pre class="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-[#111018] p-3 text-xs text-[#c6bfcd]">{{ JSON.stringify(Object.fromEntries(Object.entries(config).filter(([key])=>key!=='system_prompt')),null,2) }}</pre></UiAccordion>
  <slot/>
</div>
</template>
