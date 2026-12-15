import assert from 'node:assert/strict'
import { createViewPreferences } from '../src/view-preferences.js'
let saved='{"examples":"grid","versions":"invalid"}'
const storage={getItem:()=>saved,setItem:(_,value)=>{saved=value}}
const state=createViewPreferences(storage)
assert.equal(state.examples,'grid')
assert.equal(state.versions,'grid')
state.runs='grid'
assert.equal(JSON.parse(saved).runs,'grid')
assert.equal(createViewPreferences(storage).runs,'grid')
assert.doesNotThrow(()=>createViewPreferences({getItem(){throw Error('blocked')},setItem(){throw Error('blocked')}}).runs='grid')
console.log('Workspace view preferences persist and tolerate unavailable storage')
