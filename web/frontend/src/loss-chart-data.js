export const parameterSpecs = [
  {key:'steps', label:'Training steps', color:'#b89dc4'},
  {key:'learning_rate', label:'Learning rate', color:'#d2a288', log:true},
  {key:'lora_rank', label:'LoRA rank', color:'#9db99e'},
  {key:'lora_alpha', label:'LoRA alpha', color:'#b5ad86'},
  {key:'lora_dropout', label:'LoRA dropout', color:'#bd94a6'},
  {key:'weight_decay', label:'Weight decay', color:'#91b1b6'},
  {key:'max_seq_length', label:'Sequence length', color:'#a1a1c2'},
  {key:'seed', label:'Seed', color:'#c0aa8e'},
  {key:'batch_size', label:'Batch size', color:'#8eaf9d'},
  {key:'gradient_accumulation_steps', label:'Gradient accumulation', color:'#b39a8d'},
  {key:'epochs', label:'Epochs', color:'#b8a2bd'},
  {key:'warmup_ratio', label:'Warmup ratio', color:'#a4b098'},
  {key:'eval_interval', label:'Evaluation interval', color:'#c4a5a0'},
]

export function varyingParameters(runs) {
  return parameterSpecs.flatMap(spec => {
    const values=runs.map(run=>{
      const value=run.params?.[spec.key] ?? run.config?.[spec.key]
      return typeof value==='number' && Number.isFinite(value) ? value : null
    })
    const available=values.filter(value=>value!==null)
    if (new Set(available).size<2) return []
    return [{...spec,values,min:Math.min(...available),max:Math.max(...available)}]
  })
}

export function normalizeParameter(parameter) {
  const span=parameter.max-parameter.min
  return parameter.values.map(value=>value===null ? null : span ? 100*(value-parameter.min)/span : 0)
}

export function formatParameter(value) {
  if (!Number.isFinite(value)) return '—'
  return Number.isInteger(value) ? String(value) : String(Number(value.toPrecision(5)))
}
