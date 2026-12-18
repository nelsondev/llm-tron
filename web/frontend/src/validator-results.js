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
