import assert from 'node:assert/strict'
import { formatExample } from '../src/example-format.js'
const raw='{"hello":[true,42]}'
const json=formatExample(raw)
assert.equal(json.lang,'json')
assert.equal(json.text,JSON.stringify(JSON.parse(raw),null,2))
assert.match(json.html,/hljs-attr/)
assert.equal(raw,'{"hello":[true,42]}')
assert.equal(formatExample('```py\nprint(1)\n```').lang,'python')
assert.equal(formatExample('ordinary prose').lang,'text')
assert.equal(formatExample('42').lang,'json')
assert.match(formatExample('{"n":9007199254740993}').text,/9007199254740993/)
assert.equal((formatExample('{"a":1,"a":2}').text.match(/"a"/g)||[]).length,2)
assert.ok(!formatExample('<script>alert(1)</script>','javascript').html.includes('<script>'))
assert.ok(!formatExample('{"x":"<img src=x>"}').html.includes('<img'))
console.log('Example formatting detects formats and escapes markup')
