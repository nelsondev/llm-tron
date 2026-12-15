import assert from 'node:assert/strict'
import { settlePart } from '../src/load-part.js'
let current=true, resolveSlow, resolveFast
const slow=new Promise(r=>{resolveSlow=r}), fast=new Promise(r=>{resolveFast=r}), applied=[]
const a=settlePart(slow,()=>current,x=>applied.push(x),()=>{}), b=settlePart(fast,()=>current,x=>applied.push(x),()=>{})
resolveFast('fast');await b;assert.deepEqual(applied,['fast'])
current=false;resolveSlow('stale');await a;assert.deepEqual(applied,['fast'])
let reported=false;const result=await settlePart(Promise.reject(Error('fail')),()=>true,()=>{},()=>{reported=true})
assert.equal(result,false);assert.equal(reported,true)
console.log('Independent requests update as they finish and ignore stale navigation')
