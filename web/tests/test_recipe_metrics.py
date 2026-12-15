import importlib.util
import json
import unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('recipe_metrics', Path(__file__).resolve().parents[2] / 'worker/nvidia/recipe_metrics.py')
metrics=importlib.util.module_from_spec(spec)
spec.loader.exec_module(metrics)

class RecipeMetricsTest(unittest.TestCase):
    def test_valid_json_and_metrics_detect_duplicate_indices(self):
        ref={'recipe_type':'Soup & stew','tags':['Hot','Soup'],'ingredients':[{'index':0,'group':'Vegetables'},{'index':1,'group':'Spices & herbs'}]}
        pred={'recipe_type':'Soup & stew','tags':['Soup','Cold'],'ingredients':[{'index':0,'group':'Vegetables'},{'index':1,'group':'Spices & herbs'},{'index':1,'group':'Spices & herbs'}]}
        result=metrics.score_prediction(json.dumps(ref),json.dumps(pred))
        self.assertTrue(result['valid_json'])
        self.assertTrue(result['recipe_type_match'])
        self.assertEqual((result['ingredient_correct'], result['ingredient_total']),(1,2))
        self.assertEqual((result['tag_true_positive'],result['tag_predicted'],result['tag_expected']),(1,2,2))
        self.assertFalse(metrics.score_prediction(json.dumps(ref),'not JSON')['valid_json'])
