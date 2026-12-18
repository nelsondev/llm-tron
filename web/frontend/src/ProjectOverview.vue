<script setup>
import {computed} from 'vue'
import {ArrowRightIcon,CheckCircleIcon} from '@heroicons/vue/24/outline'
import UiAccordion from './ui/UiAccordion.vue'
import HelpPopover from './ui/HelpPopover.vue'
import {projectReadiness} from './project-readiness.js'
const props=defineProps({project:Object,summary:Object,models:{type:Array,default:()=>[]},modelsLoaded:Boolean,modelsError:String,worker:{type:Object,default:()=>({})},workerStale:Boolean,context:Object})
const emit=defineEmits(['navigate','add-model','worker','create-version'])
const next=computed(()=>props.modelsError && props.summary?.versions ? {id:'models-error',title:'Models unavailable',description:'Could not load registered models. Refresh to try again.'} : projectReadiness(props.summary,props.models,props.worker,props.modelsLoaded,props.workerStale))
function proceed(){const id=next.value.id;if(id==='model')emit('add-model');else if(id==='versions')emit('create-version');else if(id==='worker')emit('worker');else if(['examples','versions','runs','evaluation','chat'].includes(id))emit('navigate',id)}
</script>
<template>
<div class="project-home">
 <p v-if="project?.description" class="workspace-page-intro">{{ project.description }}</p>
 <section class="project-home__next"><div><p class="eyebrow">SUGGESTED NEXT STEP</p><h2>{{ next.title }}</h2><p>{{ next.description }}</p></div><button v-if="next.label" type="button" class="btn-primary" @click="proceed">{{ next.label }} <ArrowRightIcon class="h-4 w-4"/></button></section>
 <div class="project-home__stats"><button type="button" class="panel" @click="emit('navigate','examples')"><span>Working examples</span><strong>{{ summary?.total ?? '—' }}</strong></button><button type="button" class="panel" @click="emit('navigate','versions')"><span>Dataset versions</span><strong>{{ summary?.versions ?? '—' }}</strong></button><button type="button" class="panel" @click="emit('navigate','runs')"><span>Completed runs</span><strong>{{ summary?.completed_runs ?? '—' }}</strong></button><button type="button" class="panel" @click="emit('navigate','evaluation')"><span>Evaluations</span><strong>{{ summary?.completed_evaluations ?? '—' }}</strong></button></div>
 <UiAccordion title="Dataset readiness" description="Quick checks on working examples"><div v-if="summary" class="project-home__checks"><div><CheckCircleIcon/><span>Empty input or output</span><strong>{{ summary.empty_fields }}</strong></div><div><CheckCircleIcon/><span>Examples with duplicate inputs</span><strong>{{ summary.duplicate_count }}</strong></div><div><CheckCircleIcon/><span>Excluded from new snapshots</span><strong>{{ summary.excluded }}</strong></div><p>These checks are hints, not a guarantee of quality or leakage prevention. Token-length checks run when automatic sequence selection is enabled for training. <HelpPopover label="About dataset checks">Duplicate inputs are exact matches after trimming. Token counts depend on the selected model’s tokenizer. Existing dataset snapshots are not changed by edits or rejections.</HelpPopover></p><button type="button" class="btn-secondary justify-self-start" @click="emit('navigate','examples')">Open examples</button></div><p v-else class="text-xs text-[#aaa3b3]">Loading checks…</p></UiAccordion>
 <UiAccordion v-if="context?.system_prompt" title="Project instructions"><pre class="whitespace-pre-wrap break-words rounded-lg bg-[#111018] p-4 text-xs text-[#c6bfcd]">{{ context.system_prompt }}</pre></UiAccordion>
 <nav class="project-home__links" aria-label="Project sections"><button v-for="item in [{id:'examples',label:'Examples'},{id:'versions',label:'Dataset versions'},{id:'runs',label:'Training'},{id:'evaluation',label:'Evaluation'},{id:'validator',label:'Validator'},{id:'library',label:'Models & adapters'},{id:'chat',label:'Chat'}]" :key="item.id" type="button" @click="emit('navigate',item.id)">{{ item.label }} <ArrowRightIcon/></button></nav>
</div>
</template>
