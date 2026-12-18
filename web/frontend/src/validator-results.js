// The Result node defines the graph's verdict; intermediate nodes can be
// intentionally inverted, skipped, or advisory and must not be aggregated.
export function resultFor(definition, checks){
 const index=(definition?.steps || []).findIndex(step=>step.kind==='result')
 if(index<0 || !checks?.[index])return {status:'unavailable'}
 const result=checks[index]
 return ['pass','fail','error','skipped','metric'].includes(result.status) ? result : {status:'unavailable'}
}
export function resultCounts(definition, rows, side){
 const counts={pass:0,fail:0,error:0,skipped:0,metric:0,unavailable:0}
 for(const row of rows || [])counts[resultFor(definition,row[side]).status]++
 return counts
}

// Surface only terminal outputs outside the result's dependency tree. Internal
// nodes in those branches are implementation details, not separate findings.
export function advisoryResults(definition, checks){
 const steps=definition?.steps || [],edges=definition?.edges || [],result=steps.find(step=>step.kind==='result')
 const contributing=new Set(),pending=result ? [result.id] : []
 while(pending.length){const id=pending.pop();if(contributing.has(id))continue;contributing.add(id);for(const edge of edges)if(edge.to===id)pending.push(edge.from)}
 const outgoing=new Set(edges.map(edge=>edge.from))
 return steps.flatMap((step,index)=>!contributing.has(step.id) && !outgoing.has(step.id) && checks?.[index] ? [{step,check:checks[index]}] : [])
}

// Layout is presentation only; moving nodes must not invalidate saved results.
export function definitionSignature(definition){
 const clean=value=>Array.isArray(value)?value.map(clean):value && typeof value==='object' ? Object.fromEntries(Object.keys(value).filter(key=>!['x','y','source'].includes(key)).sort().map(key=>[key,clean(value[key])])) : value
 return JSON.stringify(clean(definition))
}

export async function loadEvaluationExamples(api, endpoint){
 const first=await api(`${endpoint}?page=1&page_size=20`)
 const total=first.total,hash=first.result_hash
 if(!Number.isInteger(total) || total<0 || total>100 || !hash || !Array.isArray(first.examples))throw Error('The evaluation examples could not be loaded.')
 const requests=[]
 for(let page=2;page<=Math.ceil(total/20);page++)requests.push(api(`${endpoint}?page=${page}&page_size=20`))
 const remaining=await Promise.all(requests)
 if(remaining.some(page=>page.result_hash!==hash || page.total!==total || !Array.isArray(page.examples)))throw Error('The evaluation changed while loading. Please reopen it.')
 const examples=[...first.examples,...remaining.flatMap(page=>page.examples)]
 if(examples.length!==total)throw Error('Some evaluation examples could not be loaded.')
 return {examples,hash,total}
}
