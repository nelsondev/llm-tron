<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { basicSetup } from 'codemirror'
import { EditorState, Compartment } from '@codemirror/state'
import { EditorView, keymap, tooltips, placeholder } from '@codemirror/view'
import { indentWithTab } from '@codemirror/commands'
import { StreamLanguage } from '@codemirror/language'
import { completeFromList } from '@codemirror/autocomplete'
import { json, jsonLanguage } from '@codemirror/lang-json'
import { python, pythonLanguage } from '@codemirror/lang-python'
import { javascript } from '@codemirror/lang-javascript'
import { html } from '@codemirror/lang-html'
import { css } from '@codemirror/lang-css'
import { markdown } from '@codemirror/lang-markdown'
import { yaml } from '@codemirror/lang-yaml'
import { sql } from '@codemirror/lang-sql'
import { shell } from '@codemirror/legacy-modes/mode/shell'
import { formatCode } from './code-formatter.js'
const props=defineProps({modelValue:{type:String,default:''},label:{type:String,default:'Content'},initialLanguage:{type:String,default:'text'},expression:{type:Boolean,default:false},maxLength:{type:Number,default:0},placeholderText:{type:String,default:''}})
const emit=defineEmits(['update:modelValue','save','cancel'])
function initialLanguage(){if(props.initialLanguage!=='auto')return props.initialLanguage;try {JSON.parse(props.modelValue.trim());return 'json'}catch{return 'text'}}
const mount=ref(null), language=ref(initialLanguage()), formatting=ref(false), error=ref('')
const available=[['text','Plain text'],['json','JSON'],['python','Python'],['javascript','JavaScript'],['typescript','TypeScript'],['bash','Shell'],['sql','SQL'],['xml','HTML / XML'],['css','CSS'],['yaml','YAML'],['markdown','Markdown']]
const canFormat=computed(()=>language.value!=='text')
let editor, alive=true
const syntax=new Compartment()
function languageExtension(name) {
 switch(name){case 'json':return [json(),jsonLanguage.data.of({autocomplete:completeFromList(['true','false','null'])})];case 'python':return [python(),pythonLanguage.data.of({autocomplete:completeFromList(['False','None','True','and','as','async','await','class','def','elif','else','except','for','from','if','import','in','not','or','pass','return','try','while','with','yield'])})];case 'javascript':return javascript();case 'typescript':return javascript({typescript:true});case 'xml':return html();case 'css':return css();case 'yaml':return yaml();case 'markdown':return markdown();case 'sql':return sql();case 'bash':return StreamLanguage.define(shell);default:return []}
}
async function format() {
 if(!editor || !canFormat.value || formatting.value)return
 const before=editor.state.doc.toString(), selected=language.value
 formatting.value=true;error.value=''
 try {const after=await formatCode(before,selected);if(!alive || !editor)return;if(editor.state.doc.toString()!==before || language.value!==selected){error.value='Text or language changed while formatting; try again.';return} if(after!==before)editor.dispatch({changes:{from:0,to:before.length,insert:after}})}
 catch(e){if(alive)error.value=`Unable to format: ${e.message || 'invalid input'}`}
 finally{if(alive)formatting.value=false}
}
onMounted(()=>{
 const theme=EditorView.theme({'&':{backgroundColor:'#121218',color:'#e1e0e7',fontSize:'13px'},'.cm-scroller':{fontFamily:'ui-monospace, SFMono-Regular, Consolas, monospace',maxHeight:'280px',minHeight:'120px',overflow:'auto'},'.cm-gutters':{backgroundColor:'#19191f',color:'#85838e',borderRight:'1px solid #393740'},'.cm-activeLine':{backgroundColor:'#ffffff08'},'.cm-activeLineGutter':{backgroundColor:'#24242b'},'&.cm-focused':{outline:'none'},'.cm-content':{caretColor:'#a3f4bf',padding:'12px 0',lineHeight:'1.6'},'.cm-tooltip':{border:'1px solid #496653',backgroundColor:'#18231c',color:'#e1eee5'}},{dark:true})
 editor=new EditorView({parent:mount.value,state:EditorState.create({doc:props.modelValue,extensions:[basicSetup,EditorView.lineWrapping,tooltips({parent:document.body}),theme,syntax.of(languageExtension(language.value)),...(props.placeholderText?[placeholder(props.placeholderText)]:[]),...(props.maxLength?[EditorState.transactionFilter.of(transaction=>transaction.newDoc.length<=props.maxLength || transaction.newDoc.length<transaction.startState.doc.length ? transaction : [])]:[]),keymap.of(props.expression?[indentWithTab]:[indentWithTab,{key:'Mod-s',run:()=>{emit('save');return true}},{key:'Mod-Enter',run:()=>{emit('save');return true}},{key:'Shift-Alt-f',run:()=>{format();return true}},{key:'Escape',run:()=>{emit('cancel');return true}}]),EditorView.contentAttributes.of({'aria-label':props.label}),EditorView.updateListener.of(update=>{if(update.docChanged)emit('update:modelValue',update.state.doc.toString())})]})})
})
watch(language,name=>{error.value='';if(editor)editor.dispatch({effects:syntax.reconfigure(languageExtension(name))})})
watch(()=>props.modelValue,value=>{if(editor && editor.state.doc.toString()!==value)editor.dispatch({changes:{from:0,to:editor.state.doc.length,insert:value}})})
onBeforeUnmount(()=>{alive=false;editor?.destroy();editor=null})
</script>
<template><div class="code-editor"><div class="code-editor__toolbar"><template v-if="expression"><span class="code-editor__language">JavaScript expression</span><span class="code-editor__shortcut">{{ modelValue.length }} / {{ maxLength }} characters</span></template><template v-else><label class="sr-only">Language</label><select v-model="language" class="code-editor__language" :aria-label="`${label} language`"><option v-for="[id,name] in available" :key="id" :value="id">{{ name }}</option></select><span class="code-editor__shortcut">Ctrl/⌘+S to save</span><button type="button" class="btn-secondary" :disabled="!canFormat || formatting" title="Format document (Shift+Alt+F)" @click="format">{{ formatting?'Formatting…':'Format' }}</button></template></div><div ref="mount" class="code-editor__content"></div><p v-if="error" role="alert" class="code-editor__error">{{ error }}</p><p v-else-if="!expression" class="code-editor__hint">{{ canFormat ? 'Format is optional and can be undone.' : 'Select a language for syntax highlighting and formatting.' }}</p></div></template>
