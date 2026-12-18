"""Versioned validator definitions and client-computed analysis snapshots."""
import math
import re
import json
from urllib.parse import urlsplit
from .store import canonical

KINDS={'parse_json','required','type','nonempty','regex','expression','all','any','not','result','string','number','boolean','list','api','embedding','cross_encoder','number_compare','number_range','number_math','number_clamp','example_value','text_op','value_compare','binary_math','choose','json_get','collection_op','surface_similarity'}
STATUSES={'pass','fail','error','skipped','metric'}


def validate_draft(value):
    """Store incomplete editor state safely; execution uses validate_definition."""
    if not isinstance(value,dict) or not {'graph','steps','edges'}<=set(value) or set(value)-{'graph','steps','edges','source'} or type(value['graph']) is not int or value['graph']!=1 or not isinstance(value['steps'],list) or len(value['steps'])>21 or not isinstance(value['edges'],list) or len(value['edges'])>80:
        raise ValueError('Invalid validator draft')
    if 'source' in value: validate_source(value['source'])
    nodes=set()
    fields={'name':100,'path':200,'value_type':20,'pattern':512,'flags':4,'expression':2000,'api_url':2000,'api_method':5,'api_body':5000,'api_expression':2000,'api_provider':20,'auth_mode':20,'result_operation':10,'score_url':2000,'score_model':200,'score_compare':12,'score_threshold':40,'number_operator':8,'number_target':40,'number_min':40,'number_max':40,'score_metric':20,'math_operation':20,'math_operand':40,'math_input':12,'value_field':20,'value_operation':20,'value_arg':2000,'value_arg2':2000,'value_path':200,'value_predicate':20}
    for step in value['steps']:
        if not isinstance(step,dict) or set(step)-({'id','kind','x','y','requires_json','constant'}|set(fields)): raise ValueError('Invalid validator node')
        key=step.get('id');kind=step.get('kind')
        if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,60}',key) or key=='source' or key in nodes or not isinstance(kind,str) or kind not in KINDS: raise ValueError('Invalid validator node')
        nodes.add(key)
        if any(k in step and (not isinstance(step[k],str) or len(step[k])>limit) for k,limit in fields.items()) or not isinstance(step.get('name'),str): raise ValueError('Invalid validator node fields')
        if 'auth_mode' in step and (kind not in ('api','embedding','cross_encoder') or step['auth_mode'] not in ('none','bearer','api_key') or (step.get('api_provider') in ('openai','gemini','claude') and step['auth_mode']!='none')): raise ValueError('Invalid authentication mode')
        if 'requires_json' in step and type(step['requires_json']) is not bool: raise ValueError('Invalid validator node fields')
        if 'constant' in step and not (isinstance(step['constant'],str) and len(step['constant'])<=2000 or type(step['constant']) is bool): raise ValueError('Invalid constant')
        for coordinate in ('x','y'):
            number=step.get(coordinate)
            if type(number) not in (int,float) or not math.isfinite(number) or not -5000<=number<=5000: raise ValueError('Invalid node position')
    if sum(step['kind']=='result' for step in value['steps'])>1: raise ValueError('Only one result node is allowed')
    for edge in value['edges']:
        if not isinstance(edge,dict) or not {'from','to','when'}<=set(edge) or set(edge)-{'from','to','when','port'} or not isinstance(edge['from'],str) or not isinstance(edge['to'],str) or edge['from'] not in nodes|{'source'} or edge['to'] not in nodes or edge['when'] not in ('always','pass','fail') or ('port' in edge and (not isinstance(edge['port'],str) or not re.fullmatch(r'[a-z_]{1,32}',edge['port']))): raise ValueError('Invalid validator connection')
    encoded=canonical(value)
    if len(encoded.encode('utf-8'))>128*1024: raise ValueError('Validator draft is too large')
    return encoded



def validate_portable(value):
    """Validate safe editor drafts without requiring a completed graph."""
    encoded=validate_draft(value)
    required={
        'required':('path',),'nonempty':('path',),'type':('path','value_type'),
        'regex':('pattern','flags'),'expression':('expression','requires_json'),
        'string':('constant',),'number':('constant',),'boolean':('constant',),'list':('constant',),
        'api':('api_url','api_method','api_body','api_expression'),
        'embedding':('score_url','score_model','score_compare','score_threshold'),
        'cross_encoder':('score_url','score_compare','score_threshold'),
        'number_math':('math_operation','math_operand'),'number_compare':('number_operator','number_target'),
        'number_range':('number_min','number_max'),'number_clamp':('number_min','number_max'),
        'example_value':('value_field',),'text_op':('value_operation','value_arg','value_arg2'),
        'value_compare':('value_operation',),'binary_math':('value_operation',),
        'json_get':('value_path',),'collection_op':('value_operation','value_predicate'),
        'surface_similarity':('value_operation',),
    }
    if len(value['steps'])>20 and not any(step['kind']=='result' for step in value['steps']): raise ValueError('The graph has no room for a result node')
    for step in value['steps']:
        if any(field not in step for field in required.get(step['kind'],())): raise ValueError('The graph is missing required node settings')
        if step['kind'] in ('string','number','list') and not isinstance(step['constant'],str): raise ValueError('Invalid constant')
        if step['kind']=='boolean' and type(step['constant']) is not bool: raise ValueError('Invalid constant')
    return encoded


def validate_source(value):
    if not isinstance(value,dict) or set(value)!={'x','y'}: raise ValueError('Invalid model output position')
    for number in value.values():
        if type(number) not in (int,float) or not math.isfinite(number) or not -5000<=number<=5000: raise ValueError('Invalid model output position')


def validate_definition(value):
    if not isinstance(value,dict) or set(value)-{'steps','graph','edges','source'} or not isinstance(value.get('steps'),list) or not 1<=len(value['steps'])<=21:
        raise ValueError('Add between 1 and 20 validators')
    seen=set(); steps=[]
    for step in value['steps']:
        if not isinstance(step,dict): raise ValueError('Invalid validator')
        kind=step.get('kind'); key=step.get('id'); name=step.get('name')
        if not isinstance(kind,str) or kind not in KINDS or not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,60}',key) or key in seen or not isinstance(name,str) or not 1<=len(name.strip())<=100:
            raise ValueError('Invalid validator name, type or ID')
        if kind in ('all','any','not','result','string','number','boolean','list','api','embedding','cross_encoder','number_compare','number_range','number_math','number_clamp','example_value','text_op','value_compare','binary_math','choose','json_get','collection_op','surface_similarity') and value.get('graph')!=1: raise ValueError('This node requires a graph')
        seen.add(key); normalized={'id':key,'name':name.strip(),'kind':kind}
        if 'auth_mode' in step:
            if kind not in ('api','embedding','cross_encoder') or step['auth_mode'] not in ('none','bearer','api_key') or (step.get('api_provider') in ('openai','gemini','claude') and step['auth_mode']!='none'): raise ValueError('Invalid authentication mode')
            normalized['auth_mode']=step['auth_mode']
        if value.get('graph') == 1:
            x,y=step.get('x'),step.get('y')
            if type(x) not in (int,float) or type(y) not in (int,float) or not math.isfinite(x) or not math.isfinite(y) or not -5000<=x<=5000 or not -5000<=y<=5000: raise ValueError('Invalid node position')
            normalized.update(x=x,y=y)
        if kind in ('required','type','nonempty'):
            path=step.get('path','')
            if not isinstance(path,str) or len(path)>200 or not path.strip() or any(not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*|[0-9]+',p) for p in path.split('.')):
                raise ValueError('Enter a dotted JSON field path')
            normalized['path']=path
        if kind=='type':
            field_type=step.get('value_type')
            if field_type not in ('string','number','boolean','object','array','null'): raise ValueError('Choose a field type')
            normalized['value_type']=field_type
        if kind=='regex':
            pattern=step.get('pattern'); flags=step.get('flags','')
            if not isinstance(pattern,str) or not 1<=len(pattern)<=512 or not isinstance(flags,str) or any(c not in 'imsu' for c in flags) or len(set(flags))!=len(flags):
                raise ValueError('Enter a regex up to 512 characters and flags i, m, s or u')
            normalized.update(pattern=pattern,flags=flags)
        if kind=='expression':
            expression=step.get('expression'); requires_json=step.get('requires_json',False)
            if not isinstance(expression,str) or not 1<=len(expression.strip())<=2000 or type(requires_json) is not bool: raise ValueError('Enter a JavaScript expression up to 2,000 characters')
            normalized.update(expression=expression,requires_json=requires_json)
        if kind=='result' and 'result_operation' in step:
            if step['result_operation'] not in ('all','any'): raise ValueError('Choose AND or OR for the result')
            normalized['result_operation']=step['result_operation']
        if kind in ('string','number','boolean','list'):
            constant=step.get('constant')
            if kind=='boolean':
                if type(constant) is not bool: raise ValueError('Choose true or false')
            elif not isinstance(constant,str) or len(constant)>2000: raise ValueError('Enter a constant value')
            elif kind=='number':
                try: number=float(constant)
                except ValueError: raise ValueError('Enter a finite number')
                if not math.isfinite(number): raise ValueError('Enter a finite number')
            elif kind=='list':
                try: parsed=json.loads(constant,parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
                except (ValueError,RecursionError): raise ValueError('Enter a valid JSON array')
                if not isinstance(parsed,list): raise ValueError('Enter a valid JSON array')
            normalized['constant']=constant
        value_fields={
            'example_value':('value_field',),'text_op':('value_operation','value_arg','value_arg2'),
            'value_compare':('value_operation',),'binary_math':('value_operation',),'choose':(),
            'json_get':('value_path',),'collection_op':('value_operation','value_predicate'),
            'surface_similarity':('value_operation',),
        }
        value_options={
            'example_value':('input','output','reference','example_id'),
            'text_op':('length','trim','lower','upper','split','join','substring','replace'),
            'value_compare':('eq','neq','gt','gte','lt','lte'),
            'binary_math':('add','subtract','multiply','divide','power','minimum','maximum'),
            'collection_op':('count','contains','all','any'),
            'surface_similarity':('overlap','edit_distance'),
        }
        if kind in value_fields:
            for field in value_fields[kind]:
                raw=step.get(field);limit=2000 if field in ('value_arg','value_arg2') else 200 if field=='value_path' else 20
                if not isinstance(raw,str) or len(raw)>limit: raise ValueError('Invalid value node setting')
                normalized[field]=raw
            choice=step.get('value_field') if kind=='example_value' else step.get('value_operation')
            if kind in value_options and choice not in value_options[kind]: raise ValueError('Choose a valid value node operation')
            if kind=='collection_op' and step['value_predicate'] not in ('nonempty','equals','contains'): raise ValueError('Choose a list item condition')
            if kind=='json_get' and step['value_path'] and any(not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*|[0-9]+',part) for part in step['value_path'].split('.')): raise ValueError('Enter a dotted JSON path')
            if kind=='text_op' and step['value_operation']=='replace' and not step['value_arg']: raise ValueError('Enter text to replace')
            if kind=='text_op' and step['value_operation']=='substring':
                start,end=step['value_arg'],step['value_arg2']
                if not re.fullmatch(r'[0-9]+',start) or end and (not re.fullmatch(r'[0-9]+',end) or int(end)<int(start)): raise ValueError('Enter valid substring positions')
        if kind=='number_math':
            operation=step.get('math_operation');operand=step.get('math_operand')
            binary=('add','subtract','multiply','divide','power','minimum','maximum')
            if operation not in binary+('absolute','sqrt','log','log10','exp','round','floor','ceil','sin','cos','tan','asin','acos','atan'): raise ValueError('Choose a math operation')
            if not isinstance(operand,str) or len(operand)>40: raise ValueError('Enter a math operand')
            input_mode=step.get('math_input','fixed')
            if input_mode not in ('fixed','connected') or input_mode=='connected' and operation not in binary: raise ValueError('Choose a valid math input mode')
            if operation in binary and input_mode=='fixed':
                if not re.fullmatch(r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?',operand.strip()) or not math.isfinite(float(operand)): raise ValueError('Enter a finite math operand')
            normalized.update(math_operation=operation,math_operand=operand)
            if 'math_input' in step: normalized['math_input']=input_mode
        if kind in ('number_compare','number_range','number_clamp'):
            fields=('number_target',) if kind=='number_compare' else ('number_min','number_max')
            numbers={}
            for field in fields:
                raw=step.get(field)
                if not isinstance(raw,str) or len(raw)>40 or not re.fullmatch(r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?',raw.strip()): raise ValueError('Enter a finite comparison number')
                number=float(raw)
                if not math.isfinite(number): raise ValueError('Enter a finite comparison number')
                numbers[field]=number;normalized[field]=raw
            if kind=='number_compare':
                operator=step.get('number_operator')
                if operator not in ('gt','gte','lt','lte','eq','neq'): raise ValueError('Choose a numeric comparison')
                normalized['number_operator']=operator
            elif numbers['number_min']>numbers['number_max']: raise ValueError('The minimum must not exceed the maximum')
        if kind in ('embedding','cross_encoder'):
            url=step.get('score_url'); comparison=step.get('score_compare'); threshold=step.get('score_threshold'); model=step.get('score_model'); metric=step.get('score_metric','cosine')
            if not isinstance(url,str) or len(url)>2000: raise ValueError('Enter a scoring endpoint')
            try: parsed=urlsplit(url)
            except ValueError: raise ValueError('Enter a scoring endpoint')
            if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username is not None or parsed.password is not None: raise ValueError('Enter an HTTP or HTTPS scoring URL without credentials')
            if comparison not in ('input','reference') or not isinstance(threshold,str) or len(threshold)>40: raise ValueError('Configure the scoring comparison and threshold')
            if kind=='embedding' and metric not in ('cosine','cosine_distance','euclidean','dot'): raise ValueError('Choose an embedding measure')
            if threshold.strip():
                try: number=float(threshold)
                except ValueError: raise ValueError('Enter a finite score threshold')
                if not math.isfinite(number) or kind=='embedding' and ((metric=='cosine' and not -1<=number<=1) or (metric=='cosine_distance' and not 0<=number<=2) or (metric=='euclidean' and number<0)): raise ValueError('Enter a valid score threshold')
            if kind=='embedding' and (not isinstance(model,str) or not model.strip() or len(model)>200): raise ValueError('Enter an embedding model')
            normalized.update(score_url=url,score_compare=comparison,score_threshold=threshold)
            if kind=='embedding':
                normalized['score_model']=model
                if 'score_metric' in step: normalized['score_metric']=metric
        if kind=='api':
            url=step.get('api_url');method=step.get('api_method');body=step.get('api_body');expression=step.get('api_expression')
            provider=step.get('api_provider')
            if provider is not None and provider not in ('ollama','max','openai','gemini','claude'): raise ValueError('Choose a supported API preset')
            if not isinstance(url,str) or len(url)>2000: raise ValueError('Enter an HTTP or HTTPS API URL')
            try: parsed=urlsplit(url)
            except ValueError: raise ValueError('Enter an HTTP or HTTPS API URL')
            if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username is not None or parsed.password is not None: raise ValueError('Enter an HTTP or HTTPS API URL without credentials')
            if method not in ('GET','POST') or not isinstance(body,str) or len(body)>5000 or not isinstance(expression,str) or not 1<=len(expression.strip())<=2000: raise ValueError('Configure the API method, body and response expression')
            if method=='POST':
                try: json.loads(body)
                except ValueError: raise ValueError('Enter a JSON request body')
            normalized.update(api_url=url,api_method=method,api_body=body,api_expression=expression)
            if provider is not None: normalized['api_provider']=provider
        steps.append(normalized)
    if sum(step['kind']=='result' for step in steps)>1: raise ValueError('Only one result node is allowed')
    if 'graph' not in value:
        if 'edges' in value: raise ValueError('Invalid graph format')
        return {'steps':steps}
    if type(value['graph']) is not int or value['graph']!=1 or not isinstance(value.get('edges'),list) or len(value['edges'])>80 or 'source' in seen: raise ValueError('Invalid graph format')
    incoming={}; edges=[]; pairs=set(); occupied=set(); by_id={step['id']:step for step in steps}
    def ports(node):
        kind=node['kind']
        if kind=='number_math' and node.get('math_input')=='connected': return (None,'operand')
        if kind=='example_value': return ('start',)
        if kind in ('text_op','json_get'): return ('value',)
        if kind in ('value_compare','binary_math','surface_similarity'): return ('a','b')
        if kind=='choose': return ('condition','yes','no')
        if kind=='collection_op': return ('list','item') if node['value_operation']=='contains' or node['value_operation'] in ('all','any') and node['value_predicate']!='nonempty' else ('list',)
        return None
    def output_type(node):
        kind=node['kind']
        if kind=='example_value': return 'number' if node['value_field']=='example_id' else 'text'
        if kind=='text_op': return 'number' if node['value_operation']=='length' else 'list' if node['value_operation']=='split' else 'text'
        if kind in ('binary_math','surface_similarity','number','number_math','number_clamp','embedding','cross_encoder'): return 'number'
        if kind=='collection_op': return 'number' if node['value_operation']=='count' else 'boolean'
        if kind in ('value_compare','boolean','number_compare','number_range','required','nonempty','type','regex','all','any','not'): return 'boolean'
        if kind=='string': return 'text'
        if kind=='list': return 'list'
        if kind=='parse_json': return 'json'
        return 'any'
    def input_type(node,port):
        kind=node['kind']
        if kind=='example_value': return 'control'
        if kind=='text_op': return 'list' if node['value_operation']=='join' else 'text'
        if kind in ('binary_math','number_math'): return 'number'
        if kind=='surface_similarity': return 'text'
        if kind=='json_get': return 'json'
        if kind=='choose' and port=='condition': return 'boolean'
        if kind=='collection_op' and port=='list': return 'list'
        return 'any'
    for edge in value['edges']:
        if not isinstance(edge,dict) or not {'from','to','when'}<=set(edge) or set(edge)-{'from','to','when','port'}: raise ValueError('Invalid graph connection')
        source,target,when=edge['from'],edge['to'],edge['when'];port=edge.get('port')
        if not isinstance(source,str) or not isinstance(target,str) or source not in seen|{'source'} or target not in seen or source==target or when not in ('always','pass','fail') or (source=='source' and when!='always') or (port is not None and not isinstance(port,str)) or (source,target,port) in pairs: raise ValueError('Invalid graph connection')
        node=by_id[target];named=ports(node)
        if named is not None:
            if port not in named or (target,port) in occupied: raise ValueError('Invalid or duplicate named input')
            if (source=='source') != (node['kind']=='example_value' and port=='start'): raise ValueError('Connect the correct input to the named port')
            if source!='source':
                expected=input_type(node,port);actual='boolean' if when in ('pass','fail') else output_type(by_id[source])
                if expected!='any' and actual!='any' and expected!=actual and not (expected=='json' and actual in ('text','list')): raise ValueError('Incompatible named input type')
            occupied.add((target,port))
        elif 'port' in edge: raise ValueError('Unexpected named input')
        if source in by_id and by_id[source]['kind'] in ('number_math','number_clamp','list','example_value','text_op','binary_math','choose','json_get','surface_similarity') and when!='always': raise ValueError('This node provides a value')
        if source in by_id and by_id[source]['kind']=='collection_op' and by_id[source]['value_operation']=='count' and when!='always': raise ValueError('Count provides a number')
        if source in by_id and by_id[source]['kind'] in ('embedding','cross_encoder') and not by_id[source]['score_threshold'].strip() and when!='always': raise ValueError('Score-only nodes cannot use pass or fail connections')
        gate=node['kind'] in ('all','any','not')
        if (gate or node['kind']=='result') and source=='source': raise ValueError('Connect a check to the result or logic gate')
        if source in by_id and by_id[source]['kind']=='result': raise ValueError('Result nodes cannot have outputs')
        pairs.add((source,target,port));incoming.setdefault(target,[]).append(source);edges.append({'from':source,'to':target,'when':when,**({'port':port} if port is not None else {})})
    for step in steps:
        count=len(incoming.get(step['id'],[]));kind=step['kind'];named=ports(step)
        if named is not None:
            if any((step['id'],port) not in occupied for port in named): raise ValueError('Connect every named input')
            continue
        if kind in ('all','any') and count<2: raise ValueError('All and Any need at least two inputs')
        if kind=='result' and count<1: raise ValueError('Connect at least one check to the result')
        if kind not in ('all','any','result') and count!=1: raise ValueError('Connect each node to one input')
    complete=set();visiting=set()
    def visit(node):
        if node=='source' or node in complete: return
        if node in visiting: raise ValueError('Connections cannot form a cycle')
        visiting.add(node)
        for parent in incoming.get(node,[]): visit(parent)
        visiting.remove(node);complete.add(node)
    for key in seen: visit(key)
    result={'graph':1,'steps':steps,'edges':edges}
    if 'source' in value:
        validate_source(value['source']);result['source']=value['source']
    return result


def validate_results(value, definition, examples, has_base):
    if not isinstance(value,list) or len(value)!=len(examples) or len(value)>100: raise ValueError('Analysis does not match the evaluation examples')
    if any(not isinstance(example,dict) or type(example.get('example_id')) is not int or example['example_id']<1 for example in examples): raise ValueError('Evaluation examples are invalid')
    expected=[example['example_id'] for example in examples]
    if len(set(expected))!=len(expected): raise ValueError('Evaluation example IDs must be unique')
    if [row.get('example_id') if isinstance(row,dict) else None for row in value]!=expected: raise ValueError('Analysis examples do not match the evaluation')
    ids=[s['id'] for s in definition['steps']]
    for row in value:
        if set(row)-{'example_id','base','adapter'}: raise ValueError('Invalid analysis result')
        for side in ('adapter','base'):
            checks=row.get(side)
            if side=='base' and not has_base:
                if checks is not None: raise ValueError('Unexpected base results')
                continue
            if not isinstance(checks,list) or len(checks)!=len(ids): raise ValueError('Incomplete validator results')
            for check,key in zip(checks,ids):
                if not isinstance(check,dict) or set(check)-{'id','status','message','value'} or check.get('id')!=key or not isinstance(check.get('status'),str) or check.get('status') not in STATUSES:
                    raise ValueError('Invalid validator result')
                if not isinstance(check.get('message',''),str) or len(check.get('message',''))>500: raise ValueError('Invalid validator message')
                number=check.get('value')
                if check['status']=='metric':
                    if type(number) not in (int,float) or not math.isfinite(number): raise ValueError('Invalid validator measurement')
                elif number is not None: raise ValueError('Only measurements may have numeric values')
    encoded=canonical(value)
    if len(encoded.encode())>2*1024*1024: raise ValueError('Analysis exceeds size limit')
    return encoded
