import { mathOperations } from './validator-math.js'
// Typed node definitions are shared by the editor, wiring rules and runtime.
export const valueNodeKinds=['example_value','text_op','value_compare','binary_math','choose','json_get','collection_op','surface_similarity']
export const valueDefaults={
  example_value:{value_field:'output'},text_op:{value_operation:'trim',value_arg:'',value_arg2:''},
  value_compare:{value_operation:'eq'},binary_math:{value_operation:'add'},choose:{},json_get:{value_path:''},
  collection_op:{value_operation:'count',value_predicate:'nonempty'},surface_similarity:{value_operation:'overlap'},
}
export const valueOptions={
  example_value:{label:'Example field',options:{input:'Prompt / input',output:'Model response',reference:'Reference answer',example_id:'Example ID'}},
  text_op:{label:'Operation',options:{length:'Length',trim:'Trim whitespace',lower:'Lowercase',upper:'Uppercase',split:'Split',join:'Join',substring:'Substring',replace:'Replace all'}},
  value_compare:{label:'Comparison',options:{eq:'Equal',neq:'Not equal',gt:'Greater than',gte:'At least',lt:'Less than',lte:'At most'}},
  binary_math:{label:'Operation',options:{add:'Add',subtract:'Subtract',multiply:'Multiply',divide:'Divide',power:'Power',minimum:'Minimum',maximum:'Maximum'}},
  collection_op:{label:'Operation',options:{count:'Count items',contains:'Contains value',all:'All items match',any:'Any item matches'}},
  surface_similarity:{label:'Measure',options:{overlap:'Word overlap (Jaccard)',edit_distance:'Edit distance'}},
}
export function valuePorts(node){
  if(node?.kind==='number_math' && node.math_input==='connected' && mathOperations[node.math_operation]?.operand)return [{id:null,label:'A',type:'number'},{id:'operand',label:'B',type:'number'}]
  if(!valueNodeKinds.includes(node?.kind))return null
  const p=(id,label,type)=>({id,label,type})
  switch(node.kind){
    case 'example_value':return [p('start','Start','control')]
    case 'text_op':return [p('value',node.value_operation==='join'?'List':'Text',node.value_operation==='join'?'list':'text')]
    case 'value_compare':return [p('a','A','any'),p('b','B','any')]
    case 'binary_math':return [p('a','A','number'),p('b','B','number')]
    case 'choose':return [p('condition','If','boolean'),p('yes','True','any'),p('no','False','any')]
    case 'json_get':return [p('value','JSON','json')]
    case 'collection_op':return [p('list','List','list'),...((node.value_operation==='contains' || (['all','any'].includes(node.value_operation) && node.value_predicate!=='nonempty'))?[p('item',node.value_operation==='contains'?'Item':'Match','any')]:[])]
    case 'surface_similarity':return [p('a','Text A','text'),p('b','Text B','text')]
  }
}
export function valueOutputType(node){
  if(!node)return 'control'
  switch(node.kind){
    case 'example_value':return node.value_field==='example_id'?'number':'text'
    case 'text_op':return node.value_operation==='length'?'number':node.value_operation==='split'?'list':'text'
    case 'value_compare':return 'boolean'
    case 'binary_math':case 'surface_similarity':return 'number'
    case 'collection_op':return node.value_operation==='count'?'number':'boolean'
    case 'choose':case 'json_get':return 'any'
    case 'string':return 'text';case 'list':return 'list';case 'number':case 'number_math':case 'number_clamp':case 'embedding':case 'cross_encoder':return 'number'
    case 'boolean':case 'number_compare':case 'number_range':case 'required':case 'nonempty':case 'type':case 'regex':case 'all':case 'any':case 'not':return 'boolean'
    case 'parse_json':return 'json';default:return 'any'
  }
}
export function portCompatible(source,when,port){
  if(port.type==='control')return source===null
  const actual=when==='pass'||when==='fail'?'boolean':valueOutputType(source)
  if(!source)return false
  return port.type==='any' || actual==='any' || port.type===actual || (port.type==='json' && ['text','list'].includes(actual))
}
export function valueOnly(node){return valueNodeKinds.includes(node?.kind) && !['value_compare'].includes(node.kind) && !(node.kind==='collection_op' && node.value_operation!=='count')}
const same=(a,b)=>a===b
function finite(v){return typeof v==='number' && Number.isFinite(v)}
export function computeValueNode(node,inputs,example,text){
  const value=inputs.value,a=inputs.a,b=inputs.b,op=node.value_operation
  switch(node.kind){
    case 'example_value':{
      const output=node.value_field==='output'?text:example[node.value_field]
      if(output===undefined || output===null || (node.value_field==='reference' && output===''))return {skipped:'Example field is unavailable'}
      if(node.value_field==='example_id'?!finite(output):typeof output!=='string')throw Error('Example field has an unexpected type')
      return {value:output}
    }
    case 'text_op':{
      if(op==='join'){if(!Array.isArray(value) || value.some(item=>typeof item!=='string'))throw Error('Join requires a list of text values');if(value.reduce((sum,item)=>sum+item.length,0)+Math.max(0,value.length-1)*node.value_arg.length>1000000)throw Error('Joined text is too large');return {value:value.join(node.value_arg)}}
      if(typeof value!=='string')throw Error('This operation requires text')
      switch(op){
        case 'length':return {value:Array.from(value).length}
        case 'trim':return {value:value.trim()};case 'lower':return {value:value.toLowerCase()};case 'upper':return {value:value.toUpperCase()}
        case 'split':{const pieces=value.split(node.value_arg);if(pieces.length>100000)throw Error('Split produces too many items');return {value:pieces}}
        case 'substring':{const start=Number(node.value_arg),end=node.value_arg2.trim()===''?undefined:Number(node.value_arg2);if(!Number.isInteger(start)||start<0||(end!==undefined&&(!Number.isInteger(end)||end<start)))throw Error('Enter valid nonnegative substring positions');return {value:Array.from(value).slice(start,end).join('')}}
        case 'replace':{if(!node.value_arg)throw Error('Enter text to replace');const parts=value.split(node.value_arg);if(value.length+Math.max(0,node.value_arg2.length-node.value_arg.length)*(parts.length-1)>1000000)throw Error('Replacement result is too large');return {value:parts.join(node.value_arg2)}}
      }throw Error('Choose a text operation')
    }
    case 'binary_math':{
      if(!finite(a)||!finite(b))throw Error('Both inputs must be finite numbers')
      const operations={add:()=>a+b,subtract:()=>a-b,multiply:()=>a*b,divide:()=>a/b,power:()=>a**b,minimum:()=>Math.min(a,b),maximum:()=>Math.max(a,b)}
      if(!Object.hasOwn(operations,op))throw Error('Choose a math operation');const output=operations[op]();if(!Number.isFinite(output))throw Error('The operation has no finite result');return {value:output}
    }
    case 'value_compare':{
      if(typeof a!==typeof b || !['number','string','boolean'].includes(typeof a) || (typeof a==='number'&&(!finite(a)||!finite(b))))throw Error('Compare two numbers, two text values, or two booleans')
      if(!['eq','neq'].includes(op) && typeof a==='boolean')throw Error('Booleans support equal and not equal only')
      const operations={eq:()=>same(a,b),neq:()=>!same(a,b),gt:()=>a>b,gte:()=>a>=b,lt:()=>a<b,lte:()=>a<=b}
      if(!Object.hasOwn(operations,op))throw Error('Choose a comparison');return {value:operations[op]()}
    }
    case 'choose':if(typeof inputs.condition!=='boolean')throw Error('Condition must be true or false');return {value:inputs.condition?inputs.yes:inputs.no}
    case 'json_get':{
      let root=value;if(typeof root==='string'){try{root=JSON.parse(root)}catch{throw Error('Input is not valid JSON')}}
      if(!node.value_path.trim())return {value:root}
      let current=root;for(const part of node.value_path.split('.')){if(current===null || typeof current!=='object' || !Object.hasOwn(current,part))return {skipped:`Missing field: ${node.value_path}`};current=current[part]}
      return {value:current}
    }
    case 'collection_op':{
      const list=inputs.list;if(!Array.isArray(list))throw Error('A list input is required')
      if(op==='count')return {value:list.length}
      if(op==='contains')return {value:list.some(item=>same(item,inputs.item))}
      if(!['all','any'].includes(op))throw Error('Choose a list operation')
      const predicate=item=>{if(node.value_predicate==='nonempty')return typeof item==='string'?!!item.trim():Array.isArray(item)?item.length>0:item!==null&&typeof item==='object'?Object.keys(item).length>0:false;if(node.value_predicate==='equals')return same(item,inputs.item);if(node.value_predicate==='contains')return typeof item==='string'&&typeof inputs.item==='string'&&item.includes(inputs.item);throw Error('Choose an item condition')}
      return {value:op==='all'?list.every(predicate):list.some(predicate)}
    }
    case 'surface_similarity':{
      if(typeof a!=='string'||typeof b!=='string')throw Error('Both inputs must be text')
      if(op==='overlap'){const words=s=>new Set(s.toLocaleLowerCase().match(/[\p{L}\p{N}]+/gu)||[]),x=words(a),y=words(b),union=new Set([...x,...y]);return {value:union.size?[...x].filter(word=>y.has(word)).length/union.size:1}}
      if(op==='edit_distance'){const x=Array.from(a),y=Array.from(b);if(x.length*y.length>1000000)throw Error('Text is too long for edit distance (maximum one million character pairs)');let prev=Array.from({length:y.length+1},(_,i)=>i);for(let i=1;i<=x.length;i++){const next=[i];for(let j=1;j<=y.length;j++)next[j]=Math.min(next[j-1]+1,prev[j]+1,prev[j-1]+(x[i-1]===y[j-1]?0:1));prev=next}return {value:prev[y.length]}}
      throw Error('Choose a similarity measure')
    }
  }throw Error('Unsupported value node')
}
