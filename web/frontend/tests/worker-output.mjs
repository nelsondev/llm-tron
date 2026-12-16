import assert from 'node:assert/strict'
import { formatWorkerEvent, workerOutput } from '../src/worker-output.js'
assert.equal(formatWorkerEvent('{"step":2,"loss":0.5}'),'step 2 · loss 0.5')
assert.equal(formatWorkerEvent('worker output'),'worker output')
assert.equal(formatWorkerEvent('{"step":1,"loss":0.5,"gpu_peak_bytes":1048576,"gpu_reserved_peak_bytes":2097152,"gpu_device_used_bytes":3145728}'),'step 1 · loss 0.5 · peak tensors 1 MiB · peak reserved 2 MiB · runtime used 3 MiB')
assert.equal(formatWorkerEvent('{"event":"checkpoint","step":60,"validation_loss":0.5,"best_step":60}'),'checkpoint 60 · validation loss 0.5 · best step 60')
assert.equal(formatWorkerEvent('{"event":"validation_progress","completed":2,"total":4}'),'validation: 2 / 4')
assert.deepEqual(workerOutput({state:'offline',activity:{type:'training',events:['stale']}}),[])
assert.deepEqual(workerOutput({state:'online',activity:{type:'task',progress:'{}'}}),[])
assert.deepEqual(workerOutput({state:'online',activity:{type:'task',progress:'{"completed":2}'}}),['{"completed":2}'])
assert.equal(workerOutput({state:'online',activity:{type:'training',events:Array.from({length:120},(_,i)=>String(i))}}).length,100)
console.log('Worker output uses reported events and ignores stale offline activity')
