import hljs from 'highlight.js/lib/core'
import json from 'highlight.js/lib/languages/json'
import javascript from 'highlight.js/lib/languages/javascript'
import typescript from 'highlight.js/lib/languages/typescript'
import python from 'highlight.js/lib/languages/python'
import bash from 'highlight.js/lib/languages/bash'
import sql from 'highlight.js/lib/languages/sql'
import xml from 'highlight.js/lib/languages/xml'
import css from 'highlight.js/lib/languages/css'
import yaml from 'highlight.js/lib/languages/yaml'
import markdown from 'highlight.js/lib/languages/markdown'
for (const [name,language] of Object.entries({json,javascript,typescript,python,bash,sql,xml,css,yaml,markdown})) hljs.registerLanguage(name,language)
export function prettyJson(source) {
  JSON.parse(source)
  let output='', depth=0, inString=false, escaped=false
  for(let i=0;i<source.length;i++) {
    const char=source[i]
    if(inString) { output+=char; if(escaped) escaped=false; else if(char==='\\') escaped=true; else if(char==='"') inString=false; continue }
    if(char==='"') {inString=true;output+=char;continue}
    if(/\s/.test(char))continue
    if(char==='{' || char==='[') {output+=char;depth++;let next=i+1;while(/\s/.test(source[next] || '') && next<source.length)next++;if(source[next]!=='}' && source[next]!==']')output+='\n'+'  '.repeat(depth)}
    else if(char==='}' || char===']') {depth--;let prev=i-1;while(prev>=0 && /\s/.test(source[prev]))prev--;if(source[prev]!=='{' && source[prev]!=='[')output+='\n'+'  '.repeat(depth);output+=char}
    else if(char===',') output+=',\n'+'  '.repeat(depth)
    else if(char===':') output+=': '
    else output+=char
  }
  return output
}
export function formatExample(raw, selection='auto') {
  const text=String(raw ?? '')
  let detected='text', formatted=text
  if(selection==='auto') {
    try { formatted=prettyJson(text.trim()); detected='json' }
    catch { const fenced=text.trim().match(/^```([a-zA-Z]+)\n([\s\S]*?)\n```$/); if(fenced) {const alias={js:'javascript',ts:'typescript',py:'python',sh:'bash',html:'xml',yml:'yaml',md:'markdown'};const lang=alias[fenced[1].toLowerCase()] || fenced[1].toLowerCase();if(hljs.getLanguage(lang)){detected=lang;formatted=fenced[2]}} }
  }
  const lang=selection==='auto' ? detected : selection
  if(lang==='text' || !hljs.getLanguage(lang)) return {lang:'text',text,html:''}
  const display=selection==='auto' ? formatted : text
  return {lang,text:display,html:hljs.highlight(display,{language:lang,ignoreIllegals:true}).value}
}
// Highlight the original text without reformatting it, so editing preserves bytes.
export function highlightEditable(raw) {
  const text=String(raw ?? '')
  let language=''
  try { JSON.parse(text); language='json' } catch {
    const fence=text.trim().match(/^```([a-zA-Z]+)\n/)
    if(fence) { const aliases={js:'javascript',ts:'typescript',py:'python',sh:'bash',html:'xml',yml:'yaml',md:'markdown'}; language=aliases[fence[1].toLowerCase()] || fence[1].toLowerCase() }
  }
  if(language && hljs.getLanguage(language)) return hljs.highlight(text,{language,ignoreIllegals:true}).value
  return text.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;')
}
