import assert from 'node:assert/strict'
import { formatWorkerEvent, workerOutput, workerTerminalStats } from '../src/worker-output.js'
assert.equal(formatWorkerEvent('{"step":2,"loss":0.5}'),'step 2 · loss 0.5')
assert.equal(formatWorkerEvent('worker output'),'worker output')
assert.equal(formatWorkerEvent('{"event":"gpu_memory_limit","fraction":0.75}'),'CUDA allocator limit · 75% of GPU memory')
assert.equal(formatWorkerEvent('{"event":"batch_size_reduced","step":4,"batch_size":1}'),'microbatch reduced to 1 · retry step 4')
assert.equal(formatWorkerEvent('{"event":"early_stopping","step":9,"best_step":6}'),'early stop · step 9 · best 6')
assert.equal(formatWorkerEvent('{"step":1,"loss":0.5,"gpu_peak_bytes":1048576,"gpu_reserved_peak_bytes":2097152,"gpu_device_used_bytes":3145728}'),'step 1 · loss 0.5 · peak tensors 1 MiB · peak reserved 2 MiB · runtime used 3 MiB')
assert.equal(formatWorkerEvent('{"event":"checkpoint","step":60,"validation_loss":0.5,"best_step":60}'),'checkpoint 60 · validation loss 0.5 · best step 60')
assert.equal(formatWorkerEvent('{"event":"validation_progress","completed":2,"total":4}'),'validation: 2 / 4')
assert.deepEqual(workerOutput({state:'offline',activity:{type:'training',events:['stale']}}),[])
assert.deepEqual(workerOutput({state:'online',activity:{type:'task',progress:'{}'}}),[])
assert.deepEqual(workerOutput({state:'online',activity:{type:'task',progress:'{"completed":2}'}}),[])
assert.equal(workerOutput({state:'online',activity:{type:'training',events:Array.from({length:120},(_,i)=>String(i))}}).length,100)
console.log('Worker output uses reported events and ignores stale offline activity')


const stats=workerTerminalStats({state:'online',details:{gpus:[{memory_used_mib:2048,memory_total_mib:8192}]},activity:{type:'training',steps:100,events:['not json','{"step":50,"loss":0.5}']}})
assert.equal(stats.steps.percent,50)
assert.equal(stats.vmem.percent,25)
assert.equal(workerTerminalStats({state:'online',details:{gpus:[{memory_estimate:true,memory_total_mib:8192,memory_used_mib:0}]}}).vmem,null)

const groupStats=workerTerminalStats({state:'online',activity:{type:'training',steps:100,current_step:45,events:[],group:{kind:'optuna',completed:3,total:20}}})
assert.equal(groupStats.group.percent,15)
assert.equal(groupStats.steps.percent,45)
assert.equal(workerTerminalStats({state:'offline',activity:{group:{kind:'optuna',completed:5,total:10}}}).group,null)

assert.deepEqual(workerOutput({state:'online',activity:{type:'task',kind:'playground',progress:'{"event":"chat_stream","text":"private response"}'}}),['Generating response'])
