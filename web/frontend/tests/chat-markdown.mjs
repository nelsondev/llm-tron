import assert from 'node:assert/strict'
import {renderChatMarkdown} from '../src/chat-markdown.js'
const formatted=renderChatMarkdown('**Hello**\n\n```json\n{"ok": true}\n```')
assert.match(formatted, /<strong>Hello<\/strong>/)
assert.match(formatted, /chat-code__header"><span>json<\/span>/)
assert.match(formatted, /hljs-attr/)
assert.match(renderChatMarkdown('<img src=x onerror=alert(1)>'), /&lt;img/)
assert.doesNotMatch(renderChatMarkdown('[click](javascript:alert%281%29)'), /href="javascript:/i)
assert.doesNotMatch(renderChatMarkdown('![remote](https://example.com/image.png)'), /<img/i)
assert.match(renderChatMarkdown('[safe](https://example.com)'), /rel="noopener noreferrer"/)
assert.doesNotMatch(renderChatMarkdown('```html\n<script>alert(1)</script>\n```'), /<script>/i)
assert.match(renderChatMarkdown('```html\n<script>alert(1)</script>\n```'), /&lt;/)
console.log('Chat Markdown formats code and treats model output as untrusted text')
