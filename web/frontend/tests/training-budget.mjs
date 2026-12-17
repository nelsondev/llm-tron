import assert from 'node:assert/strict'
import { recommendedTrialPresets } from '../src/training-budget.js'
assert.deepEqual(recommendedTrialPresets(null), {quick:{trials:6,hours:1},balanced:{trials:12,hours:4},thorough:{trials:24,hours:12}})
assert.equal(recommendedTrialPresets({attempts:2,completed:1,seconds_per_attempt:100}).thorough.trials,24)
assert.equal(recommendedTrialPresets({attempts:3,completed:0,seconds_per_attempt:100}).balanced.trials,12)
const observed = recommendedTrialPresets({attempts:50,completed:10,seconds_per_attempt:144})
assert.equal(observed.quick.trials,20)
assert.equal(observed.balanced.trials,80)
assert.equal(observed.thorough.trials,96)
assert.equal(recommendedTrialPresets({attempts:3,completed:1,seconds_per_attempt:100000}).quick.trials,2)
console.log('Training budgets use comparable observed trial throughput with safe fallbacks')
