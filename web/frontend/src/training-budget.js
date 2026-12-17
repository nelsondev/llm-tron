// Step budgets are approximate dataset exposures for sampling with replacement.
export function recommendedStepRange(examples, batchSize, accumulation, preset = 'balanced') {
  if (![examples, batchSize, accumulation].every(value => Number.isFinite(value) && value > 0)) return null
  const epochs = {quick: [0.5, 1], balanced: [1, 3], thorough: [2, 5]}[preset] || [1, 3]
  const perEpoch = examples / (batchSize * accumulation)
  const low = Math.min(9999, Math.max(1, Math.ceil(perEpoch * epochs[0])))
  const high = Math.min(10000, Math.max(low + 1, Math.ceil(perEpoch * epochs[1])))
  return [low, high]
}

// Observed wall time includes setup, validation and pruning for prior trials.
export function recommendedTrialPresets(timing) {
  const hours = {quick:1, balanced:4, thorough:12}
  const defaults = {quick:6, balanced:12, thorough:24}
  const seconds = timing?.seconds_per_attempt
  const usable = Number.isFinite(seconds) && seconds > 0 && timing?.attempts >= 3 && timing?.completed >= 1
  return Object.fromEntries(Object.entries(hours).map(([name, budget]) => [name, {
    hours:budget,
    trials:usable ? Math.max(2, Math.min(96, Math.floor(budget * 3600 * 0.8 / seconds))) : defaults[name],
  }]))
}
