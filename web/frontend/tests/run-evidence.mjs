import assert from 'node:assert/strict'
import {runEvidence} from '../src/run-evidence.js'
const detail={run:{status:'cancelled'},overview:{attempt_id:2,pruned_at_step:12,best_step:10,best_validation_loss:.2,adapter_available:false},events:[{attempt_id:1,message:'{"step":4,"loss":0.01}'},{attempt_id:2,message:'{"step":10,"loss":0.5,"validation_loss":0.2}'}],validator_events:[],artifacts:[{attempt_id:1,name:'evaluation.json'}]}
const evidence=runEvidence(detail)
assert.equal(evidence.state,'Pruned')
assert.equal(evidence.points.length,1)
assert.equal(evidence.bestStep,10)
assert.equal(evidence.partial,true)
assert.equal(evidence.adapterAvailable,false)
assert.equal(evidence.comparisonAvailable,false)
assert.equal(runEvidence({run:{status:'draft'},events:[],artifacts:[]}).bestLoss,undefined)
console.log('Run evidence respects attempt provenance and partial studies')
