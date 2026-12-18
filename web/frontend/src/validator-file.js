export const GRAPH_FILE_FORMAT='llm-tron-validator'
export const GRAPH_FILE_VERSION=1
export const GRAPH_FILE_MAX_BYTES=256*1024
export function encodeGraphFile(definition){return JSON.stringify({format:GRAPH_FILE_FORMAT,version:GRAPH_FILE_VERSION,definition},null,2)+'\n'}
export function decodeGraphFile(text){
  if(typeof text!=='string' || new TextEncoder().encode(text).length>GRAPH_FILE_MAX_BYTES)throw Error('Graph file must be under 256 KB.')
  let file;try{file=JSON.parse(text)}catch{throw Error('This file is not valid JSON.')}
  if(!file || Array.isArray(file) || file.format!==GRAPH_FILE_FORMAT || file.version!==GRAPH_FILE_VERSION || !file.definition || typeof file.definition!=='object' || Array.isArray(file.definition))throw Error('This is not a supported LLM-Tron graph file.')
  return file.definition
}
export function downloadGraphFile(definition,name='validator'){
  const content=encodeGraphFile(definition),url=URL.createObjectURL(new Blob([content],{type:'application/json'})),link=document.createElement('a')
  link.href=url;link.download=`${String(name).trim().replace(/[^a-z0-9_-]+/gi,'-').replace(/^-+|-+$/g,'').slice(0,60) || 'validator'}.llmtron-graph.json`;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000)
}
