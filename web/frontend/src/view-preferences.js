import { reactive, watch } from 'vue'
const KEY='llmtron.workspace.views.v1'
const defaults={examples:'grid',versions:'grid',runs:'grid',evaluations:'grid',projects:'grid',models:'grid'}
export function createViewPreferences(storage) {
  let saved={}
  try { saved=JSON.parse(storage?.getItem(KEY) || '{}') || {} } catch { /* ignore corrupt or unavailable storage */ }
  const state=reactive(Object.fromEntries(Object.entries(defaults).map(([key,value])=>[key,['list','grid'].includes(saved[key]) ? saved[key] : value])))
  watch(state,value=>{try {storage?.setItem(KEY,JSON.stringify(value))} catch { /* private browsing or full storage */ }},{deep:true,flush:'sync'})
  return state
}
let storage
try { if(typeof window!=='undefined') storage=window.localStorage } catch { /* storage can be unavailable */ }
export const viewPreferences=createViewPreferences(storage)
