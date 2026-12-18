import MarkdownIt from 'markdown-it'
import {formatExample} from './example-format.js'

// Treat model output as untrusted text. Raw HTML and remote images are disabled.
const markdown = new MarkdownIt({html:false,linkify:false,breaks:true})
markdown.disable('image')
const aliases={js:'javascript',ts:'typescript',py:'python',sh:'bash',html:'xml',yml:'yaml',md:'markdown'}
markdown.renderer.rules.fence=(tokens,index)=>{
  const token=tokens[index],requested=token.info.trim().split(/\s+/)[0].toLowerCase(),language=aliases[requested] || requested
  const formatted=formatExample(token.content,language || 'auto')
  const code=formatted.lang==='text' ? markdown.utils.escapeHtml(token.content) : formatted.html
  const label=markdown.utils.escapeHtml(requested || (formatted.lang==='text' ? 'text' : formatted.lang))
  return `<div class="chat-code"><div class="chat-code__header"><span>${label}</span><button type="button" class="chat-code__copy" aria-label="Copy code">Copy</button></div><pre class="example-code"><code>${code}</code></pre></div>\n`
}
const defaultLinkOpen=markdown.renderer.rules.link_open || ((tokens,index,options,_env,self)=>self.renderToken(tokens,index,options))
markdown.renderer.rules.link_open=(tokens,index,options,env,self)=>{
  tokens[index].attrSet('target','_blank');tokens[index].attrSet('rel','noopener noreferrer')
  return defaultLinkOpen(tokens,index,options,env,self)
}
export function renderChatMarkdown(value){return markdown.render(String(value ?? ''))}
