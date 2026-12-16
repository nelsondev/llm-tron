"""Coverage for sequence recommendations and worker capability gating."""
import importlib.util
import unittest
from pathlib import Path

from llmtron.training_options import advanced_options

spec = importlib.util.spec_from_file_location('worker_train', Path(__file__).resolve().parents[2] / 'worker/nvidia/train.py')
train = importlib.util.module_from_spec(spec)
spec.loader.exec_module(train)


class AutoSequenceTests(unittest.TestCase):
    def test_smallest_supported_limit_covers_all_examples(self):
        self.assertEqual(train.choose_sequence_limit([1, 512], 3072), 512)
        self.assertEqual(train.choose_sequence_limit([512, 513, 900], 3072), 1024)
        self.assertEqual(train.choose_sequence_limit([2049], 3072), 3072)

    def test_never_silently_truncates(self):
        with self.assertRaisesRegex(ValueError, 'no truncation'):
            train.choose_sequence_limit([1025], 1024)
        with self.assertRaises(ValueError):
            train.choose_sequence_limit([], 3072)

    def test_option_requires_boolean(self):
        self.assertTrue(advanced_options({'settings_version': 2, 'auto_sequence_length': True}, 20)['auto_sequence_length'])
        self.assertFalse(advanced_options({'settings_version': 2}, 20)['auto_sequence_length'])
        with self.assertRaises(ValueError):
            advanced_options({'settings_version': 2, 'auto_sequence_length': 'yes'}, 20)


if __name__ == '__main__':
    unittest.main()
