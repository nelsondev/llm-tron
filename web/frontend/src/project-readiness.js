// Records indicate what exists, not whether a dataset or hardware is suitable.
export function projectReadiness(summary,models,worker,modelsLoaded=true,workerStale=false){
 if(!summary)return {id:'loading',title:'Loading project',description:'Checking what is available.'}
 if(!summary.total)return {id:'examples',title:'Add examples',description:'Start with inputs and the answers you want the model to learn.',label:'Open examples'}
 if(!summary.versions)return {id:'versions',title:'Create a dataset version',description:'Save a snapshot of your working examples for training.',label:'Create a version'}
 if(!modelsLoaded)return {id:'loading-models',title:'Checking models',description:'Loading registered models.'}
 if(!models.some(model=>model.status==='verified') && models.some(model=>model.status==='pending') && !workerStale && worker?.state!=='online')return {id:'worker',title:'Connect a worker',description:'A worker checks registered models and runs jobs.',label:'Connect worker'}
 if(!models.some(model=>model.status==='verified') && models.some(model=>model.status==='pending'))return {id:'checking-model',title:'Checking model',description:'Waiting for the worker to verify your registered model.'}
 if(!models.some(model=>model.status==='verified'))return {id:'model',title:'Add a model',description:'Register a starting model and let the worker check it.',label:'Add model'}
 if(workerStale)return {id:'worker-unknown',title:'Checking worker',description:'Waiting for a current connection status.'}
 if(worker?.state!=='online')return {id:'worker',title:'Connect a worker',description:'A worker runs training and evaluation on your machine.',label:'Connect worker'}
 if(worker?.details?.training_supported===false)return {id:'worker',title:'Worker needs a GPU',description:'Connect a worker with a supported GPU before training.',label:'Worker settings'}
 if(!summary.completed_runs)return {id:'runs',title:'Start training',description:'Create a draft using a dataset version and a verified model.',label:'Open training'}
 if(!summary.completed_evaluations)return {id:'evaluation',title:'Compare results',description:'Evaluate a trained adapter against its starting model.',label:'Open evaluations'}
 return {id:'chat',title:'Try your model',description:'Chat with a model or return to any project section.',label:'Open chat'}
}
