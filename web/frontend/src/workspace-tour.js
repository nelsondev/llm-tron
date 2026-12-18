export function tourSteps(hasProject){
 const steps=[
  {target:'projects',title:'Start with a project',text:'Keep the examples, training runs, evaluations, and chat for one task together.',action:'After this tour, use the plus to create a project.'},
  {target:'models',title:'Choose a base model',text:'Register a Hugging Face model and revision. Your worker checks whether it can load the model.',action:'Use the plus to add a model when you are ready.'},
  {target:'worker',title:'Connect your worker',text:'The worker runs on your GPU machine and connects to this workspace. Its status and current activity appear here.',action:'Open Settings to connect or manage your worker.'},
 ]
 if(hasProject)steps.push(
  {target:'section-examples',project:true,title:'Bring in examples',text:'Add examples or import a JSONL file with inputs and the responses you want.',action:'Good examples establish the behavior you want to teach.'},
  {target:'section-versions',project:true,title:'Create a dataset version',text:'Freeze a snapshot of your examples and choose how to split training and validation data.',action:'Training runs use a version so results remain reproducible.'},
  {target:'section-runs',project:true,title:'Train your model',text:'Create a single training run or let automatic tuning explore settings for you.',action:'Start with a preset, then inspect the results.'},
  {target:'section-evaluation',project:true,title:'Compare the results',text:'Evaluate a trained adapter and compare its answers with the starting model.',action:'Review example outputs, not just the training loss.'},
  {target:'section-validator',project:true,title:'Build your own checks',text:'Connect validator nodes to describe what a useful answer looks like for your task.',action:'Use the graph to inspect evaluation results and chat responses.'},
  {target:'section-chat',project:true,title:'Try it in chat',text:'Chat with a base model or one of your trained adapters in this project.',action:'You can turn on the project validator for responses.'},
 )
 else steps.push({target:'projects',title:'Explore your project',text:'Once you create a project, its navigation leads you through examples, dataset versions, training, evaluation, validation, and chat.',action:'You can replay this tour later from the question mark in the sidebar.'})
 return steps
}
export function placeTourCard(target,card,viewport){
 const margin=12,gap=18,w=Math.min(card.width,viewport.width-2*margin),h=Math.min(card.height,viewport.height-2*margin)
 const clamp=(v,min,max)=>Math.max(min,Math.min(v,max))
 const options=[
  {side:'left',space:viewport.width-target.right,x:target.right+gap,y:target.top},
  {side:'right',space:target.left,x:target.left-gap-w,y:target.top},
  {side:'top',space:viewport.height-target.bottom,x:target.left,y:target.bottom+gap},
  {side:'bottom',space:target.top,x:target.left,y:target.top-gap-h},
 ]
 const chosen=options.find(o=>o.space >= ((o.side==='left'||o.side==='right')?w:h)+gap+margin)
 if(!chosen)return {x:clamp((viewport.width-w)/2,margin,viewport.width-w-margin),y:clamp(viewport.height-h-margin,margin,viewport.height-h-margin),width:w,side:null}
 const x=clamp(chosen.x,margin,viewport.width-w-margin),y=clamp(chosen.y,margin,viewport.height-h-margin)
 const arrow=chosen.side==='left'||chosen.side==='right'?clamp(target.top+target.height/2-y,18,Math.max(18,h-18)):clamp(target.left+target.width/2-x,18,Math.max(18,w-18))
 return {x,y,width:w,side:chosen.side,arrow}
}
