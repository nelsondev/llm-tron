import unittest
from llmtron.validators import validate_definition

class ValidatorGraphTest(unittest.TestCase):
    def setUp(self):
        self.graph={'graph':1,'steps':[{'id':'json','name':'JSON','kind':'parse_json','x':80,'y':100},{'id':'check','name':'Check','kind':'regex','pattern':'hello','flags':'i','x':400,'y':100}], 'edges':[{'from':'source','to':'json','when':'always'},{'from':'json','to':'check','when':'fail'}]}

    def test_graph_round_trip(self):
        self.assertEqual(validate_definition(self.graph),self.graph)

    def test_logic_gate_multiple_inputs(self):
        graph={'graph':1,'steps':[{'id':'a','name':'A','kind':'parse_json','x':0,'y':0},{'id':'b','name':'B','kind':'parse_json','x':0,'y':0},{'id':'gate','name':'Both','kind':'all','x':1,'y':1}],'edges':[{'from':'source','to':'a','when':'always'},{'from':'source','to':'b','when':'always'},{'from':'a','to':'gate','when':'always'},{'from':'b','to':'gate','when':'always'}]}
        self.assertEqual(validate_definition(graph),graph)
        with self.assertRaises(ValueError): validate_definition({**graph,'edges':graph['edges'][:-1]})

    def test_result_node_and_terminal_rules(self):
        result={'id':'result','name':'Validation result','kind':'result','x':600,'y':100}
        graph={**self.graph,'source':{'x':70,'y':200},'steps':self.graph['steps']+[result],'edges':self.graph['edges']+[{'from':'b','to':'result','when':'always'}]}
        # Use the actual ID of the second check.
        graph['edges'][-1]['from']='check'
        self.assertEqual(validate_definition(graph),graph)
        with self.assertRaises(ValueError): validate_definition({**graph,'edges':graph['edges']+[{'from':'result','to':'json','when':'always'}]})

    def test_result_accepts_multiple_inputs_and_operation(self):
        nodes=[{'id':'a','name':'A','kind':'boolean','constant':True,'x':0,'y':0},{'id':'b','name':'B','kind':'boolean','constant':False,'x':0,'y':0},{'id':'end','name':'Result','kind':'result','result_operation':'any','x':600,'y':0}]
        graph={'graph':1,'steps':nodes,'edges':[{'from':'source','to':'a','when':'always'},{'from':'source','to':'b','when':'always'},{'from':'a','to':'end','when':'always'},{'from':'b','to':'end','when':'always'}]}
        self.assertEqual(validate_definition(graph),graph)
        from llmtron.validators import validate_draft
        validate_draft(graph)
        with self.assertRaises(ValueError): validate_definition({**graph,'steps':nodes[:-1]+[{**nodes[-1],'result_operation':'bad'}]})

    def test_constants_and_api_validation(self):
        nodes=[{'id':'text','name':'Text','kind':'string','constant':'grade','x':0,'y':0},{'id':'api','name':'API','kind':'api','api_url':'http://localhost:11434/api/generate','api_provider':'ollama','api_method':'POST','api_body':'{"prompt":"{{text}}"}','api_expression':'response.ok','x':300,'y':0}]
        graph={'graph':1,'steps':nodes,'edges':[{'from':'source','to':'text','when':'always'},{'from':'text','to':'api','when':'always'}]}
        self.assertEqual(validate_definition(graph),graph)
        from llmtron.validators import validate_draft
        validate_draft(graph)
        for url in ('file:///etc/passwd','http://user:pass@localhost/','not-a-url'):
            with self.subTest(url=url),self.assertRaises(ValueError):
                validate_definition({**graph,'steps':[nodes[0],{**nodes[1],'api_url':url}]})

    def test_semantic_scoring_nodes(self):
        from llmtron.validators import validate_draft
        for kind in ('embedding','cross_encoder'):
            node={'id':'score','name':'Score','kind':kind,'x':0,'y':0,'score_url':'http://localhost:8080/rerank','score_compare':'reference','score_threshold':''}
            if kind=='embedding': node['score_model']='embeddinggemma'
            graph={'graph':1,'steps':[node],'edges':[{'from':'source','to':'score','when':'always'}]}
            validate_draft(graph)
            self.assertEqual(validate_definition(graph),graph)
            with self.assertRaises(ValueError): validate_definition({**graph,'steps':[{**node,'score_url':'http://user:password@localhost/'}]})
            with self.assertRaises(ValueError): validate_definition({**graph,'steps':[{**node,'score_threshold':'NaN'}]})
            if kind=='embedding':
                with self.assertRaises(ValueError): validate_definition({**graph,'steps':[{**node,'score_threshold':'1.1'}]})

    def test_numeric_comparisons(self):
        from llmtron.validators import validate_draft
        source={'id':'number','name':'Number','kind':'number','constant':'0.8','x':0,'y':0}
        for node in ({'id':'check','name':'Compare','kind':'number_compare','number_operator':'gte','number_target':'0.8','x':300,'y':0},{'id':'check','name':'Range','kind':'number_range','number_min':'-1','number_max':'1','x':300,'y':0}):
            graph={'graph':1,'steps':[source,node],'edges':[{'from':'source','to':'number','when':'always'},{'from':'number','to':'check','when':'always'}]}
            validate_draft(graph)
            self.assertEqual(validate_definition(graph),graph)
            invalid={**node,('number_target' if node['kind']=='number_compare' else 'number_min'):'NaN'}
            with self.assertRaises(ValueError): validate_definition({**graph,'steps':[source,invalid]})
        invalid={**node,'number_min':'2','number_max':'1'}
        with self.assertRaises(ValueError): validate_definition({**graph,'steps':[source,invalid]})

    def test_embedding_measures_and_math_nodes(self):
        from llmtron.validators import validate_draft
        embedding={'id':'e','name':'Embed','kind':'embedding','x':0,'y':0,'score_url':'http://localhost:11434/api/embed','score_model':'embeddinggemma','score_compare':'reference','score_threshold':'1.5','score_metric':'cosine_distance'}
        transform={'id':'m','name':'Math','kind':'number_math','x':300,'y':0,'math_operation':'multiply','math_operand':'100'}
        graph={'graph':1,'steps':[embedding,transform],'edges':[{'from':'source','to':'e','when':'always'},{'from':'e','to':'m','when':'always'}]}
        validate_draft(graph);self.assertEqual(validate_definition(graph),graph)
        for invalid in ({**embedding,'score_metric':'cosine'},{**embedding,'score_metric':'other'}):
            with self.assertRaises(ValueError): validate_definition({**graph,'steps':[invalid,transform]})
        for invalid in ({**transform,'math_operation':'other'},{**transform,'math_operand':'NaN'}):
            with self.assertRaises(ValueError): validate_definition({**graph,'steps':[embedding,invalid]})
        clamp={'id':'m','name':'Clamp','kind':'number_clamp','x':300,'y':0,'number_min':'0','number_max':'1'}
        self.assertEqual(validate_definition({**graph,'steps':[embedding,clamp]})['steps'][1]['kind'],'number_clamp')
        for operation in ('sin','cos','tan','asin','acos','atan','log10'):
            unary={**transform,'math_operation':operation,'math_operand':''}
            self.assertEqual(validate_definition({**graph,'steps':[embedding,unary]})['steps'][1]['math_operation'],operation)
        unary={**transform,'math_operation':'sqrt','math_operand':''}
        self.assertEqual(validate_definition({**graph,'steps':[embedding,unary]})['steps'][1]['math_operation'],'sqrt')

    def test_named_ports_and_value_nodes(self):
        from llmtron.validators import validate_draft
        nodes=[{'id':'a','name':'Response','kind':'example_value','value_field':'output','x':0,'y':0}, {'id':'b','name':'Reference','kind':'example_value','value_field':'reference','x':0,'y':200}, {'id':'c','name':'Overlap','kind':'surface_similarity','value_operation':'overlap','x':300,'y':0}]
        graph={'graph':1,'steps':nodes,'edges':[{'from':'source','to':'a','when':'always','port':'start'},{'from':'source','to':'b','when':'always','port':'start'},{'from':'a','to':'c','when':'always','port':'a'},{'from':'b','to':'c','when':'always','port':'b'}]}
        validate_draft(graph);self.assertEqual(validate_definition(graph),graph)
        with self.assertRaises(ValueError): validate_definition({**graph,'edges':graph['edges'][:-1]})
        with self.assertRaises(ValueError): validate_definition({**graph,'edges':graph['edges'][:-1]+[{**graph['edges'][-1],'port':'a'}]})
        with self.assertRaises(ValueError): validate_definition({**graph,'steps':nodes[:-1]+[{**nodes[-1],'value_operation':'bogus'}]})

    def test_unified_math_connected_input(self):
        from llmtron.validators import validate_draft
        nodes=[{'id':'a','name':'A','kind':'number','constant':'8','x':0,'y':0}, {'id':'b','name':'B','kind':'number','constant':'2','x':0,'y':200}, {'id':'m','name':'Math','kind':'number_math','math_operation':'subtract','math_input':'connected','math_operand':'','x':300,'y':0}]
        graph={'graph':1,'steps':nodes,'edges':[{'from':'source','to':'a','when':'always'},{'from':'source','to':'b','when':'always'},{'from':'a','to':'m','when':'always'},{'from':'b','to':'m','when':'always','port':'operand'}]}
        validate_draft(graph);self.assertEqual(validate_definition(graph),graph)
        with self.assertRaises(ValueError): validate_definition({**graph,'edges':graph['edges'][:-1]})
        with self.assertRaises(ValueError): validate_definition({**graph,'steps':nodes[:-1]+[{**nodes[-1],'math_operation':'sqrt'}]})

    def test_list_constant(self):
        from llmtron.validators import validate_draft
        nodes=[{'id':'list','name':'List','kind':'list','constant':'["flour", "sugar"]','x':0,'y':0},{'id':'count','name':'Count','kind':'collection_op','value_operation':'count','value_predicate':'nonempty','x':300,'y':0}]
        graph={'graph':1,'steps':nodes,'edges':[{'from':'source','to':'list','when':'always'},{'from':'list','to':'count','when':'always','port':'list'}]}
        validate_draft(graph);self.assertEqual(validate_definition(graph),graph)
        for invalid in ('{}','[NaN]','bad'):
            with self.assertRaises(ValueError): validate_definition({**graph,'steps':[{**nodes[0],'constant':invalid},nodes[1]]})

    def test_invalid_graphs(self):
        invalid=[
            [{'from':'json','to':'check','when':'pass'},{'from':'check','to':'json','when':'pass'}],
            [{'from':'source','to':'json','when':'always'}],
            [{'from':'source','to':'json','when':'always'},{'from':'source','to':'json','when':'always'}],
            [{'from':'source','to':'json','when':'fail'},{'from':'json','to':'check','when':'always'}],
        ]
        for edges in invalid:
            with self.subTest(edges=edges), self.assertRaises(ValueError):
                validate_definition({**self.graph,'edges':edges})
