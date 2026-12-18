import assert from 'node:assert/strict'
import { createServer } from 'vite'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'

// Rendering a saved provider node must not take down the graph or its inspector.
const vite=await createServer({server:{middlewareMode:true},appType:'custom',logLevel:'silent'})
try{
  const [{default:Flow},{default:Inspector},{inferencePresets}]=await Promise.all([
    vite.ssrLoadModule('/src/ValidatorFlow.vue'),vite.ssrLoadModule('/src/ValidatorInspector.vue'),vite.ssrLoadModule('/src/inference-presets.js'),
  ])
  for(const [provider,preset] of Object.entries(inferencePresets)){
    const node={id:'judge',kind:'api',name:preset.label,api_provider:provider,api_url:preset.url,api_method:'POST',api_body:preset.body,api_expression:preset.expression,x:0,y:0}
    const html=await renderToString(createSSRApp({render:()=>h('div',[
      h(Flow,{steps:[node],edges:[],selectedId:'judge',source:{x:0,y:0},kinds:[],projectName:'Test'}),
      h(Inspector,{node}),
    ])}))
    assert.ok(html.includes(preset.label),provider)
    assert.ok(html.includes('Judging prompt'),provider)
    assert.ok(html.includes('Enter a model name'),provider)
  }
  for(const node of [
    {id:'source',kind:'source',name:'Model output'},
    {id:'embed',kind:'embedding',name:'Embedding similarity',score_url:'http://localhost:11434/api/embed',score_model:'embeddinggemma',score_compare:'reference',score_threshold:'',x:0,y:0},
    {id:'cross',kind:'cross_encoder',name:'Cross-encoder score',score_url:'http://localhost:8080/rerank',score_compare:'input',score_threshold:'',x:0,y:0},
    {id:'compare',kind:'number_compare',name:'Compare',number_operator:'gte',number_target:'0.8',x:0,y:0},
    {id:'range',kind:'number_range',name:'Range',number_min:'0',number_max:'1',x:0,y:0},
    {id:'math',kind:'number_math',name:'Math',math_operation:'multiply',math_operand:'100',x:0,y:0},
    {id:'list_constant',kind:'list',name:'List',constant:'[]',x:0,y:0},
    {id:'field',kind:'example_value',name:'Example field',value_field:'output',x:0,y:0},
    {id:'text',kind:'text_op',name:'Text',value_operation:'replace',value_arg:'x',value_arg2:'y',x:0,y:0},
    {id:'compare_values',kind:'value_compare',name:'Compare',value_operation:'eq',x:0,y:0},
    {id:'binary',kind:'binary_math',name:'Math',value_operation:'add',x:0,y:0},
    {id:'choose',kind:'choose',name:'Choose',x:0,y:0},
    {id:'get',kind:'json_get',name:'JSON',value_path:'items.0',x:0,y:0},
    {id:'list',kind:'collection_op',name:'List',value_operation:'all',value_predicate:'equals',x:0,y:0},
    {id:'similarity',kind:'surface_similarity',name:'Similarity',value_operation:'overlap',x:0,y:0},
  ]){
    const html=await renderToString(createSSRApp({render:()=>h('div',[h(Inspector,{node}),...(node.kind==='source'?[]:[h(Flow,{steps:[node],edges:[],selectedId:node.id,source:{x:0,y:0},kinds:[],projectName:'Test'})])])}))
    assert.ok(html.includes('How it works'),node.kind)
    if(['embedding','cross_encoder'].includes(node.kind))assert.ok(html.includes('Service endpoint'),node.kind)
    if(node.kind==='embedding')assert.ok(html.includes('Connect Score output') && !html.includes('Connect Pass output'),node.kind)
    if(node.kind==='number_compare')assert.ok(html.includes('Comparison'),node.kind)
    if(node.kind==='list')assert.ok(html.includes('List items (JSON)') && html.includes('Connect Value output'),node.kind)
    if(node.kind==='binary_math')assert.ok(html.includes('A (number)') && html.includes('B (number)'),node.kind)
    if(node.kind==='number_math')assert.ok(html.includes('Operation') && html.includes('Connect Value output') && !html.includes('Connect Pass output'),node.kind)
  }
  const {default:Library}=await vite.ssrLoadModule('/src/ValidatorLibraryDialog.vue')
  const credentialHtml=await renderToString(createSSRApp({render:()=>h(Inspector,{node:{id:'openai',name:'OpenAI',kind:'api',api_provider:'openai',api_url:inferencePresets.openai.url,api_method:'POST',api_body:inferencePresets.openai.body,api_expression:inferencePresets.openai.expression}}, {credentials:()=>h('span','Session key field')})}))
  assert.ok(credentialHtml.includes('Session key field'))
  const libraryHtml=await renderToString(createSSRApp({render:()=>h(Library,{api:async()=>({graphs:[]}),definition:{graph:1,steps:[],edges:[]}})}))
  assert.ok(libraryHtml.includes('Graph library') && libraryHtml.includes('Save to library'))
  console.log('Saved inference nodes and inspectors render for every provider')
}finally{await vite.close()}
