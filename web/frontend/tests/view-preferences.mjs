import assert from 'node:assert/strict'
import { createViewPreferences } from '../src/view-preferences.js'
let saved='{"examples":"grid","versions":"invalid"}'
const storage={getItem:()=>saved,setItem:(_,value)=>{saved=value}}
const defaults=createViewPreferences({getItem:()=>null})
assert.ok(Object.values(defaults).every(value=>value==='grid'))
const state=createViewPreferences(storage)
assert.equal(state.examples,'grid')
assert.equal(state.versions,'grid')
state.runs='list'
assert.equal(JSON.parse(saved).runs,'list')
assert.equal(createViewPreferences(storage).runs,'list')
assert.doesNotThrow(()=>createViewPreferences({getItem(){throw Error('blocked')},setItem(){throw Error('blocked')}}).runs='grid')
console.log('Workspace view preferences persist and tolerate unavailable storage')
