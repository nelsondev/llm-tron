import { valuePorts, valueOnly, portCompatible } from './validator-values.js'
// Logic gates combine results; other nodes have one input and may fan out.
export const GRID_SIZE=20
export function numericOnly(node){return ['number_math','number_clamp','list'].includes(node?.kind) || scoreOnly(node) || valueOnly(node)}
export function scoreOnly(node){return !!node && ['embedding','cross_encoder'].includes(node.kind) && !String(node.score_threshold || '').trim()}
export function snapToGrid(value){return Math.round(value/GRID_SIZE)*GRID_SIZE}
export function toGraph(definition){
  const steps=(definition.steps || []).map((step,i)=>({...step,...(step.kind==='binary_math'?{kind:'number_math',math_operation:step.value_operation,math_operand:'1',math_input:'connected'}:{}),x:step.x ?? 280+(i%4)*250,y:step.y ?? 100+Math.floor(i/4)*180}))
  const legacyMath=new Set((definition.steps || []).filter(step=>step.kind==='binary_math').map(step=>step.id))
  const edges=definition.graph===1 ? (definition.edges || []).map(edge=>{if(!legacyMath.has(edge.to))return {...edge};const {port,...rest}=edge;return port==='b'?{...rest,port:'operand'}:rest}) : steps.map((step,i)=>({from:i ? steps[i-1].id : 'source',to:step.id,when:'always'}))
  if(!steps.some(step=>step.kind==='result')){
    const used=new Set(steps.map(step=>step.id));let id='validation_result';while(used.has(id))id+='_'
    const last=steps[steps.length-1];steps.push({id,kind:'result',name:'Validation result',x:last ? Math.min(5000,last.x+300) : 700,y:last ? last.y : 160})
    if(last)edges.push({from:last.id,to:id,when:'always'})
  }
  return {graph:1,steps,edges,source:definition.source ? {...definition.source} : {x:40,y:160}}
}
export function graphProblem(graph){
  const nodes=new Map(graph.steps.map(s=>[s.id,s])),incoming=new Map(),pairs=new Set(),occupied=new Set()
  if(graph.steps.filter(step=>step.kind==='result').length>1)return 'Only one result node is allowed.'
  for(const edge of graph.edges){
    const target=nodes.get(edge.to),source=nodes.get(edge.from),ports=valuePorts(target)
    if(!target || (edge.from!=='source' && !source) || edge.from===edge.to || !['always','pass','fail'].includes(edge.when) || (edge.from==='source' && edge.when!=='always'))return 'A connection is invalid.'
    if(scoreOnly(source) && edge.when!=='always')return 'A score-only node has an old Pass or Fail connection. Remove it, or set a minimum score.'
    if(numericOnly(source) && edge.when!=='always')return 'A value-only node has a Pass or Fail connection. Remove it or change the node.'
    const pair=`${edge.from}:${edge.to}:${edge.port || ''}`
    if(pairs.has(pair))return 'These nodes are already connected.'
    if(ports){
      const port=ports.find(item=>item.id===(edge.port ?? null)),key=`${edge.to}:${edge.port || ''}`
      if(!port)return 'A connection refers to an unavailable input. Reconnect it to a named port.'
      if(occupied.has(key))return 'Each named input accepts one connection.'
      if(!portCompatible(edge.from==='source'?null:source,edge.when,port))return `The ${port.label} input needs ${port.type}.`
      occupied.add(key)
    }else{
      if(edge.port!==undefined)return 'This node does not have named inputs.'
      if((['all','any','not'].includes(target.kind) || target.kind==='result') && edge.from==='source')return 'Connect a check to the result or logic gate.'
    }
    if(source?.kind==='result')return 'The result node cannot have an output.'
    pairs.add(pair);if(!incoming.has(edge.to))incoming.set(edge.to,[]);incoming.get(edge.to).push(edge)
  }
  const done=new Set(),visiting=new Set()
  function visit(id){if(id==='source'||done.has(id))return false;if(visiting.has(id))return true;visiting.add(id);for(const edge of incoming.get(id)||[])if(visit(edge.from))return true;visiting.delete(id);done.add(id);return false}
  for(const id of nodes.keys())if(visit(id))return 'Connections cannot form a cycle.'
  for(const [id,node] of nodes){const edges=incoming.get(id)||[],count=edges.length,ports=valuePorts(node)
    if(ports){if(ports.some(port=>!edges.some(edge=>(edge.port ?? null)===port.id)))return `Connect every named input on ${node.name || 'the node'}.`;continue}
    if(['all','any'].includes(node.kind)&&count<2)return 'All and Any need at least two inputs.'
    if(node.kind==='result'&&count<1)return 'Connect at least one check to the result.'
    if(!['all','any','result'].includes(node.kind)&&count!==1)return 'Connect each node to one input.'
  }return ''
}

export function rewireEdges(steps,edges,from,to,when,detached=null,targetPort=null){
  const target=steps.find(step=>step.id===to),source=steps.find(step=>step.id===from),ports=valuePorts(target)
  if(!target || (from!=='source' && !source) || source?.kind==='result' || from===to)throw Error('Choose a valid input and output.')
  if(!['always','pass','fail'].includes(when) || (from==='source' && when!=='always'))throw Error('Choose a valid output.')
  if(numericOnly(source) && when!=='always')throw Error(scoreOnly(source)?'Set a minimum score before connecting Pass or Fail.':'This node provides a numeric value, not Pass or Fail.')
  if(ports){const port=ports.find(item=>item.id===(targetPort ?? null));if(!port)throw Error('Choose a named input.');if(!portCompatible(from==='source'?null:source,when,port))throw Error(`The ${port.label} input needs ${port.type}.`)}
  else if(['all','any','not','result'].includes(target.kind)&&from==='source')throw Error('Connect a check to the result or logic gate.')
  const multiple=['all','any','result'].includes(target.kind)
  const candidate=edges.filter(e=>!(detached && e.from===detached.from && e.to===detached.to && (e.port || '')===(detached.port || ''))).filter(e=>ports ? !(e.to===to && (e.port ?? null)===(targetPort ?? null)) : multiple ? !(e.from===from && e.to===to) : e.to!==to)
  if(candidate.length>=80)throw Error('A graph can contain at most 80 connections.')
  const parents=new Map();for(const edge of candidate){if(!parents.has(edge.to))parents.set(edge.to,[]);parents.get(edge.to).push(edge.from)}
  const seen=new Set(),stack=[from];while(stack.length){const node=stack.pop();if(node===to)throw Error('Connections cannot form a cycle.');if(!seen.has(node)){seen.add(node);stack.push(...(parents.get(node)||[]))}}
  return [...candidate,{from,to,when,...(ports && targetPort!==null?{port:targetPort}:{})}]
}

export function autoLayout(steps,edges,heights={}){
  const memo=new Map(),visiting=new Set()
  function level(id){
    if(id==='source')return 0
    if(memo.has(id))return memo.get(id)
    if(visiting.has(id))return 1
    visiting.add(id);const parents=edges.filter(edge=>edge.to===id).map(edge=>level(edge.from));visiting.delete(id)
    const depth=Math.min(14,1+(parents.length?Math.max(...parents):0));memo.set(id,depth);return depth
  }
  const columns=new Map(),positions={}
  for(const step of steps){const depth=level(step.id);if(!columns.has(depth))columns.set(depth,[]);columns.get(depth).push(step)}
  for(const [depth,nodes] of columns){
    nodes.sort((a,b)=>a.y-b.y || a.x-b.x || a.id.localeCompare(b.id))
    const sizes=nodes.map(node=>Math.max(120,Number(heights[node.id]) || 176,72+edges.filter(edge=>edge.to===node.id).length*16))
    const gap=60,total=sizes.reduce((sum,size)=>sum+size,0)+gap*Math.max(0,nodes.length-1);let cursor=-total/2
    nodes.forEach((node,i)=>{positions[node.id]={x:snapToGrid(depth*330),y:snapToGrid(cursor)};cursor+=sizes[i]+gap})
  }
  return {source:{x:0,y:0},positions}
}
