import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

from llmtron import jobs, tasks
from llmtron.store import canonical, database

spec = importlib.util.spec_from_file_location('inference', Path(__file__).resolve().parents[2] / 'worker/nvidia/inference.py')
inference = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inference)


class ComparisonTests(unittest.TestCase):
    def test_same_examples_with_and_without_adapter(self):
        class Model:
            disabled = False
            @contextlib.contextmanager
            def disable_adapter(self):
                self.disabled = True
                try: yield
                finally: self.disabled = False
        model = Model()
        calls = []
        def generate(text):
            calls.append((text, model.disabled))
            return {'output': 'answer' if model.disabled else ('answer' if text == 'one' else 'other')}
        payload = {'adapter_path':'adapter', 'compare_base':True, 'version_id':3, 'examples':[{'id':1,'input':'one','output':'answer'},{'id':2,'input':'two','output':'answer'}]}
        log = io.StringIO()
        with contextlib.redirect_stdout(log): result = inference.evaluate_examples(payload, model, generate)
        self.assertEqual(calls, [('one',True),('one',False),('two',True),('two',False)])
        self.assertEqual(result['base_aggregate']['exact_match'], 2)
        self.assertEqual(result['aggregate']['exact_match'], 1)
        self.assertEqual(result['examples'][1]['base']['output'], 'answer')
        progress = [json.loads(line.removeprefix('LLM_TRON_PROGRESS ')) for line in log.getvalue().splitlines()]
        self.assertEqual([p['completed'] for p in progress], [0,1,2,3,4])
        self.assertTrue(all(p['total']==4 for p in progress))

    def test_claim_requires_capability_and_completion_requires_both_sides(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        context = database(Path(temp.name) / 'test.db')
        db = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        jobs.install(db); tasks.install(db)
        payload = {'compare_base':True,'examples':[{'id':1}]}
        db.execute("INSERT INTO worker_tasks(id,kind,payload) VALUES (1,'evaluation',?)",(canonical(payload),))
        db.commit()
        self.assertIsNone(tasks.claim(db)); db.commit()
        task=tasks.claim(db,['evaluation_comparison_v1']); db.commit()
        with self.assertRaisesRegex(ValueError,'incomplete'):
            tasks.update(db,1,task['lease'],'completed',{'examples':[{}]})
        result={'base_aggregate':{'examples':1,'exact_match':0},'aggregate':{'examples':1,'exact_match':1},'examples':[{'base':{'output':'no'}}]}
        self.assertEqual(tasks.update(db,1,task['lease'],'completed',result), 'completed')
        self.assertEqual(json.loads(db.execute('SELECT result FROM worker_tasks WHERE id=1').fetchone()[0]), result)

if __name__ == '__main__': unittest.main()
