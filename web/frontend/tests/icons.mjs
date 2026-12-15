import { createSSRApp, h } from 'vue'
import { renderToString } from '@vue/server-renderer'
import { PlusIcon } from '@heroicons/vue/24/outline'
import assert from 'node:assert/strict'
const html = await renderToString(createSSRApp({ render: () => h(PlusIcon, { style: { width: '16px', height: '16px', flex: 'none' } }) }))
assert.match(html, /style="[^"]*width:16px/)
assert.match(html, /style="[^"]*height:16px/)
assert.match(html, /style="[^"]*flex:none/)
console.log('Heroicons render with explicit sizes')
