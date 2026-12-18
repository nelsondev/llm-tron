<script setup>
import { computed, defineAsyncComponent, ref } from 'vue'
import UiAccordion from './ui/UiAccordion.vue'
import UiTabBar from './ui/UiTabBar.vue'
import HelpPopover from './ui/HelpPopover.vue'
import {workerActivity} from './worker-activity.js'
import {runEvidence} from './run-evidence.js'
const RunLossChart=defineAsyncComponent(()=>import('./RunLossChart.vue'))
const props=defineProps({detail:{type:Object,required:true}, eventText:{type:Function,required:true},worker:{type:Object,default:()=>({})},workerStale:Boolean})
const tab=ref('overview')
const tabs=[{id:'overview',label:'Overview'},{id:'validator',label:'Validator'},{id:'setup',label:'Setup & files'},{id:'activity',label:'Activity'}]
const evidence=computed(()=>runEvidence(props.detail))
const summary=computed(()=>props.detail.overview || {})
const liveActivity=computed(()=>{const view=workerActivity(props.worker,props.workerStale);return view.activity?.type==='training' && Number(view.activity.id)===Number(props.detail.run.id) ? view : null})
const config=computed(()=>{try{return typeof props.detail.run.config==='string'?JSON.parse(props.detail.run.config):props.detail.run.config||{}}catch{return {}}})
const parsed=computed(()=>evidence.value.parsed)
const steps=computed(()=>evidence.value.points)
const lastStep=computed(()=>steps.value.at(-1)?.step ?? null)
const trainLoss=computed(()=>parsed.value.filter(e=>Number.isFinite(e.loss)).at(-1)?.loss ?? null)
const validLoss=computed(()=>parsed.value.filter(e=>Number.isFinite(e.validation_loss)).at(-1)?.validation_loss ?? null)
const bestLoss=computed(()=>evidence.value.bestLoss)
const graphChecks=computed(()=>evidence.value.graphChecks)
const graphNodeNames=computed(()=>Object.fromEntries((config.value.checkpoint_validation?.definition?.steps || []).map(step=>[step.id,step.name])))
const shownConfig=computed(()=>{const result=Object.fromEntries(Object.entries(config.value).filter(([key])=>key!=='system_prompt'));if(result.checkpoint_validation){const {definition,...metadata}=result.checkpoint_validation;result.checkpoint_validation=metadata}return result})
const milestones=computed(()=>evidence.value.events.filter(e=>{try{const v=JSON.parse(e.message);return ['early_stopping','batch_size_reduced','attention_implementation','sequence_selected','gpu_memory_limit','over_limit','checkpoint'].includes(v.event)}catch{return e.kind==='state'}}).slice(-8).reverse())
const shownStatus=computed(()=>evidence.value.state)
const fmt=value=>value==null?'—':Number(value).toFixed(4)
</script>
<template>
<div class="run-overview">
  <UiTabBar v-model="tab" :tabs="tabs" prefix="run-detail" label="Training run sections"/>
  <div v-show="tab==='overview'" id="run-detail-panel-overview" role="tabpanel" aria-labelledby="run-detail-tab-overview" class="run-overview__panel">
  <div class="run-overview__hero"><div><p class="eyebrow">TRAINING RUN</p><h3>{{ detail.run.name }}</h3><p>{{ summary.trial_number != null ? `Study trial #${summary.trial_number} · ` : '' }}{{ detail.run.base_model }}</p></div><span class="run-overview__status">{{ shownStatus }}</span></div>
  <p v-if="liveActivity" class="mt-3 text-xs text-[#aaa3b3]">Worker · {{ liveActivity.headline }}<span v-if="liveActivity.progress"> · {{ liveActivity.progress.completed }} / {{ liveActivity.progress.total }}</span></p>
  <dl class="run-overview__identity"><div><dt>Model revision</dt><dd>{{ config.model_revision || 'Not recorded' }}</dd></div><div><dt>Dataset</dt><dd>{{ summary.dataset_name || `Dataset #${detail.run.version_id}` }}</dd></div><div><dt>Retained adapter</dt><dd>{{ evidence.adapterAvailable ? (summary.selected_checkpoint != null ? `Checkpoint ${summary.selected_checkpoint}` : 'Available · checkpoint not recorded') : 'Not available' }}</dd></div><div><dt>{{ summary.best_step != null ? 'Best recorded checkpoint' : 'Best shown checkpoint' }}</dt><dd>{{ evidence.bestStep != null ? `Step ${evidence.bestStep}` : 'Not recorded' }}</dd></div></dl>
  <p v-if="summary.attempt_error" class="run-overview__notice run-overview__notice--error">{{ summary.attempt_error }}</p>
  <p v-if="evidence.pruned" class="run-overview__notice">Pruned at step {{ summary.pruned_at_step }} · partial results.</p>
  <p v-if="detail.run.status==='draft'" class="run-overview__notice">Draft · not yet queued.</p>
  <p v-else-if="detail.run.status==='queued'" class="run-overview__notice">Waiting for an available, compatible worker.</p>
  <p v-else-if="detail.run.status==='interrupted'" class="run-overview__notice">Worker connection interrupted.</p>

  <div class="run-overview__metrics"><div><span>Steps recorded</span><strong>{{ lastStep ?? '—' }}<small v-if="config.steps"> / {{ config.steps }}</small></strong></div><div><span>Latest training loss</span><strong>{{ fmt(trainLoss) }}</strong></div><div><span>Latest validation</span><strong>{{ fmt(validLoss) }}</strong></div><div><span>{{ summary.best_validation_loss != null ? 'Best recorded validation' : 'Best shown validation' }}</span><strong>{{ fmt(bestLoss) }}</strong></div></div>
  <section class="run-overview__section"><div class="run-overview__section-title"><div><h4>Loss over time <HelpPopover label="About training and validation loss">Training loss measures fit to training examples; validation loss measures fit to validation examples. Lower loss does not guarantee better responses.</HelpPopover></h4></div></div><p v-if="evidence.partial" class="run-overview__notice">{{ summary.events_truncated ? 'Recent events only; older points may be missing. ' : '' }}{{ evidence.pruned ? 'Pruned · incomplete curve.' : ['failed','interrupted','cancelled'].includes(detail.run.status) ? 'Run ended early · incomplete curve.' : ['running','preparing','cancelling'].includes(detail.run.status) ? 'Run in progress.' : '' }}</p><RunLossChart :events="evidence.events"/></section>
  </div>
  <div v-show="tab==='validator'" id="run-detail-panel-validator" role="tabpanel" aria-labelledby="run-detail-tab-validator" class="run-overview__panel">
  <section v-if="config.checkpoint_validation" class="run-overview__section"><div class="run-overview__section-title"><div><h4>Validator at checkpoints</h4><p>Enabled · {{ graphChecks.length ? `Last check: step ${graphChecks[0].step}.` : 'No checks recorded yet.' }} <HelpPopover label="About checkpoint validation">These observations do not change loss, early stopping, or checkpoint selection.</HelpPopover></p></div></div><div v-if="graphChecks.length" class="checkpoint-checks"><UiAccordion v-for="check in graphChecks" :key="check.event_record.id" :title="`Step ${check.step}`" :description="check.error || (check.counts ? `${check.counts.pass || 0} passed · ${check.counts.fail || 0} failed · ${check.counts.error || 0} errors · ${check.counts.skipped || 0} skipped${check.mean!=null ? ` · mean ${Number(check.mean).toPrecision(4)}` : ''}` : 'Graph check recorded')"><div class="checkpoint-checks__examples"><div v-if="check.nodes?.length" class="checkpoint-checks__nodes"><h5>Node results</h5><div v-for="node in check.nodes" :key="node[0]"><strong>{{ graphNodeNames[node[0]] || node[0] }}</strong><span>{{ node[1] }} passed · {{ node[2] }} failed<span v-if="node[4]"> · {{ node[4] }} errors</span><span v-if="node[5]"> · {{ node[5] }} skipped</span><span v-if="node[3]"> · {{ node[3] }} measured<span v-if="node[6]!=null">, mean {{ node[6] }}</span></span></span></div><p v-if="check.omitted_nodes">{{ check.omitted_nodes }} additional nodes omitted from this event.</p></div><p v-if="check.error" class="text-sm">{{ check.error }}</p><div v-for="(example,index) in check.examples || []" :key="index" class="checkpoint-checks__example"><strong>Example #{{ example.example_id }} · {{ example.status }}<span v-if="example.value!=null"> · {{ example.value }}</span></strong><p v-if="example.message">{{ example.message }}</p><pre v-if="example.output">{{ example.output }}</pre></div><p v-if="check.omitted_examples" class="text-xs">{{ check.omitted_examples }} additional examples included in the counts.</p></div></UiAccordion></div><p v-else class="text-xs text-[#aaa3b3]">Graph checks appear after the configured checkpoint interval.</p></section>
  <section v-if="!config.checkpoint_validation" class="run-overview__section"><div class="run-overview__section-title"><div><h4>Validator at checkpoints</h4><p>Not enabled for this run.</p></div></div></section>
  </div>
  <div v-show="tab==='setup'" id="run-detail-panel-setup" role="tabpanel" aria-labelledby="run-detail-tab-setup" class="run-overview__panel">
  <section class="run-overview__section"><div class="run-overview__section-title"><div><h4>Training setup</h4></div></div><dl class="run-overview__facts"><div><dt>Model</dt><dd>{{ detail.run.base_model }}</dd></div><div><dt>Revision</dt><dd>{{ config.model_revision || 'Not recorded' }}</dd></div><div><dt>Learning rate</dt><dd>{{ config.learning_rate ?? '—' }}</dd></div><div><dt>LoRA rank / alpha</dt><dd>{{ config.lora_rank ?? '—' }} / {{ config.lora_alpha ?? '—' }}</dd></div><div><dt>Batch / accumulation</dt><dd>{{ config.batch_size ?? '—' }} / {{ config.gradient_accumulation_steps ?? '—' }}</dd></div><div><dt>Sequence limit</dt><dd>{{ config.auto_sequence_length ? 'Automatic · up to ' : '' }}{{ config.max_seq_length ?? '—' }}</dd></div></dl></section>
  <UiAccordion title="Configuration and provenance" description="View all recorded settings"><pre class="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-[#111018] p-3 text-xs text-[#c6bfcd]">{{ JSON.stringify(shownConfig,null,2) }}</pre></UiAccordion>
  <slot/>
  </div>
  <div v-show="tab==='activity'" id="run-detail-panel-activity" role="tabpanel" aria-labelledby="run-detail-tab-activity" class="run-overview__panel">
  <section class="run-overview__section"><div class="run-overview__section-title"><div><h4>Key events</h4></div></div><div v-if="milestones.length" class="run-overview__timeline"><div v-for="event in milestones" :key="event.id"><span class="run-overview__dot"></span><div><p>{{ eventText(event) }}</p><small>{{ event.created_at }}</small></div></div></div><p v-else class="text-xs text-[#aaa3b3]">No key events recorded yet.</p></section>
  <UiAccordion title="Full recent activity" description="Up to 200 of the latest recorded events"><div class="max-h-64 overflow-auto rounded-lg bg-[#111018] p-3 font-mono text-xs leading-relaxed text-[#c6bfcd]"><p v-if="!evidence.events.length" class="text-[#8a8295]">No events yet.</p><p v-for="event in evidence.events" :key="event.id" class="whitespace-pre-wrap break-all">{{ eventText(event) }}</p></div></UiAccordion>
  </div>
</div>
</template>
