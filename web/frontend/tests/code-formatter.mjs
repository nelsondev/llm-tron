import assert from 'node:assert/strict'
import { formatCode } from '../src/code-formatter.js'
const large='{"value":9007199254740993}'
assert.match(await formatCode(large,'json'),/9007199254740993/)
assert.match(await formatCode('const x={a:1}','javascript'),/const x =/)
assert.match(await formatCode('select * from recipes','sql'),/SELECT/i)
const python=(await import('@wasm-fmt/ruff_fmt/node')).format
const bash=(await import('@wasm-fmt/shfmt/node')).format
assert.match(await formatCode('x=1\n','python',{python}),/x = 1/)
assert.match(await formatCode('echo   hi\n','bash',{bash}),/echo hi/)
for(const [language,source] of [['typescript','const x:number=1'],['xml','<div><span>hi</span></div>'],['css','a{color:red}'],['yaml','a: 1'],['markdown','# Heading']]) assert.ok((await formatCode(source,language)).length>0)
await assert.rejects(()=>formatCode('{','json'))
await assert.rejects(()=>formatCode('plain','text'))
console.log('Code formatting is explicit, validates input, and preserves large JSON numbers')
