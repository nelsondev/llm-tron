import { analyzeValidators } from './validator-engine.js'
let resume=null, busy=false
self.onmessage=async event=>{
  if(event.data?.continue){if(resume){const next=resume;resume=null;next()}return}
  if(busy)return
  busy=true
  try{
    const trace=event.data.trace ? async step=>{self.postMessage({trace:step});if(step.phase==='before')await new Promise(resolve=>{resume=resolve})} : null
    self.postMessage({results:await analyzeValidators(event.data.definition,event.data.evaluation,progress=>self.postMessage({progress}),event.data.credentials || {},trace)})
  }catch(error){self.postMessage({error:error?.message || 'Analysis failed'})}
  finally{busy=false}
}
