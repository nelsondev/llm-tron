// Apply independent responses as soon as they arrive, but never after navigation.
export async function settlePart(promise, isCurrent, apply, report) {
  try { const data=await promise; if(isCurrent()) apply(data); return true }
  catch(error) { if(isCurrent()) report(error); return false }
}
