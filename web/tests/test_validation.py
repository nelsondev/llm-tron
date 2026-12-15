import unittest
from llmtron.validation import cross_split_warnings, validate_label

class ValidationTest(unittest.TestCase):
    def test_groups_and_near_duplicates_do_not_cross_splits(self):
        examples = [{'id': 1, 'original_split': 'train', 'group_key': 'group-a', 'input': 'A unique training example'}]
        heldout = [{'source_id': 'test', 'input': 'Different input', 'source_record': '{"group_id":"group-a"}'}]
        self.assertEqual(cross_split_warnings(examples, heldout), [('1', 'test')])
        text = 'A longer example containing enough words to check close duplicates accurately. '
        examples[0].update(group_key='', input=text * 2)
        heldout[0].update(source_record='{}', input=(text * 2).replace('accurately', 'accurately!'))
        self.assertEqual(cross_split_warnings(examples, heldout), [('1', 'test')])

    def test_generic_schema_validation(self):
        schema = {'type':'object','required':['category'],'properties':{'category':{'enum':['a','b']}}}
        self.assertEqual(validate_label({'category':'a'},schema), {'category':'a'})
        with self.assertRaises(ValueError): validate_label({'category':'c'},schema)
        with self.assertRaises(ValueError): validate_label({},schema)
