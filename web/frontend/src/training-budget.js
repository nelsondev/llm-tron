// Step budgets are approximate dataset exposures for sampling with replacement.
export function recommendedStepRange(examples, batchSize, accumulation, preset = 'balanced') {
  if (![examples, batchSize, accumulation].every(value => Number.isFinite(value) && value > 0)) return null
  const epochs = {quick: [0.5, 1], balanced: [1, 3], thorough: [2, 5]}[preset] || [1, 3]
  const perEpoch = examples / (batchSize * accumulation)
  const low = Math.min(9999, Math.max(1, Math.ceil(perEpoch * epochs[0])))
  const high = Math.min(10000, Math.max(low + 1, Math.ceil(perEpoch * epochs[1])))
  return [low, high]
}
