import json
import tempfile
import unittest
from pathlib import Path
from llmtron.store import database, canonical, create_version
from llmtron.yumtron import cross_split_warnings, validate_human_label
from llmtron.jobs import queue_run


def recipe(name, ingredients):
    return canonical({'name': name, 'ingredients': [{'name': i} for i in ingredients]})


class YumtronIsolationTest(unittest.TestCase):
    def test_flags_cross_split_duplicate_ingredient_set_even_with_different_names(self):
        rows = [{'id': 1, 'original_split': 'train', 'input': recipe('Dish A', ['rice','salt'])}]
        test = [{'source_id': 'heldout', 'input': recipe('Different dish', ['rice','salt'])}]
        self.assertEqual(cross_split_warnings(rows, test), [('1','heldout')])

    def test_original_group_id_cannot_cross_into_heldout(self):
        train=[{'id':1,'original_split':'train','group_key':'same-group','input':recipe('Apple',['apple'])}]
        held=[{'source_id':'test','source_record':canonical({'group_id':'same-group'}),'input':recipe('Unrelated',['rice'])}]
        self.assertEqual(cross_split_warnings(train,held), [('1','test')])

    def test_preserved_versions_exclude_heldout_and_block_training(self):
        with tempfile.TemporaryDirectory() as tmp, database(Path(tmp)/'db') as db:
            pid=db.execute("INSERT INTO projects(name,description,task_type) VALUES ('x','','text')").lastrowid
            schema={'properties':{'recipe_type':{'enum':['Other']},'tags':{'items':{'enum':[]}},'ingredients':{'items':{'properties':{'group':{'enum':['Pantry & other']}}}}}}
            db.execute("INSERT INTO project_context(project_id,details,system_prompt,output_schema,training_block_reason,split_policy) VALUES (?,'{}','prompt',?,'blocked','preserve')",(pid,canonical(schema)))
            for split, name, ing in [('train','apple tart',['apple','flour']), ('valid','rice bowl',['rice','onion'])]:
                target={"recipe_type":"Other","tags":[],"ingredients":[{"index":i,"group":"Pantry & other"} for i in range(len(ing))]}
                eid=db.execute("INSERT INTO examples(project_id,input,output,label_origin,review_state) VALUES (?,?,?,'model-assisted','unreviewed')",(pid,recipe(name,ing),canonical(target))).lastrowid
                db.execute("INSERT INTO example_sources(example_id,source_id,original_split,source_record) VALUES (?, ?, ?, '{}')",(eid,name,split))
            db.execute("INSERT INTO heldout_examples(project_id,source_id,input,source_record) VALUES (?, 'test', ?, '{}')",(pid,recipe('berry pie',['berry','sugar'])))
            vid=create_version(db,pid,{'name':'v'})
            self.assertEqual([tuple(r) for r in db.execute('SELECT split,count(*) FROM version_examples WHERE version_id=? GROUP BY split',(vid,))],[('train',1),('valid',1)])
            rid=db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,?,'x','x','{}','draft')",(pid,vid)).lastrowid
            with self.assertRaisesRegex(ValueError,'blocked'): queue_run(db,pid,rid)
            db.execute("UPDATE heldout_examples SET input=? WHERE project_id=?",(recipe('same ingredients',['apple','flour']),pid))
            with self.assertRaisesRegex(ValueError,'duplicates'): create_version(db,pid,{'name':'v2'})

    def test_human_label_schema_and_index_validation(self):
        schema={'properties':{'recipe_type':{'enum':['Other']},'tags':{'items':{'enum':['Sweet']}},'ingredients':{'items':{'properties':{'group':{'enum':['Fruits']}}}}}}
        inp=recipe('apple', ['apple'])
        good={'recipe_type':'Other','tags':['Sweet'],'ingredients':[{'index':0,'group':'Fruits'}]}
        self.assertEqual(validate_human_label(inp,good,schema),good)
        good['ingredients'][0]['index']=1
        with self.assertRaises(ValueError): validate_human_label(inp,good,schema)
