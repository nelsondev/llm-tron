let pythonFormatter, shellFormatter
async function pythonFormat() {
  if (!pythonFormatter) pythonFormatter=import('@wasm-fmt/ruff_fmt/vite').then(async module=>{await module.default();return module.format}).catch(error=>{pythonFormatter=null;throw error})
  return pythonFormatter
}
async function shellFormat() {
  if (!shellFormatter) shellFormatter=import('@wasm-fmt/shfmt/vite').then(async module=>{await module.default();return module.format}).catch(error=>{shellFormatter=null;throw error})
  return shellFormatter
}
export async function formatCode(source, language, overrides={}) {
  if(language==='text') throw Error('Select a language to format this text.')
  if(language==='python') return (overrides.python || await pythonFormat())(source,'example.py')
  if(language==='bash') return (overrides.bash || await shellFormat())(source,'example.sh',{indent:2})
  if(language==='sql') return (await import('sql-formatter')).format(source,{language:'sql'})
  const prettier=await import('prettier/standalone')
  let parser,plugins
  if(language==='json' || language==='javascript') {parser=language==='json'?'json':'babel';plugins=await Promise.all([import('prettier/plugins/babel'),import('prettier/plugins/estree')])}
  else if(language==='typescript') {parser='typescript';plugins=await Promise.all([import('prettier/plugins/typescript'),import('prettier/plugins/estree')])}
  else if(language==='xml') {parser='html';plugins=[await import('prettier/plugins/html')]}
  else if(language==='css') {parser='css';plugins=[await import('prettier/plugins/postcss')]}
  else if(language==='yaml') {parser='yaml';plugins=[await import('prettier/plugins/yaml')]}
  else if(language==='markdown') {parser='markdown';plugins=[await import('prettier/plugins/markdown')]}
  else throw Error('Formatting is unavailable for this language.')
  return prettier.format(source,{parser,plugins})
}
