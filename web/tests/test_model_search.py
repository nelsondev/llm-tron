import json
import unittest
from urllib.parse import parse_qs, urlparse
from llmtron.model_search import search_models


class Response:
    def __init__(self, data): self.data=json.dumps(data).encode()
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def read(self, limit): return self.data[:limit]


class ModelSearchTests(unittest.TestCase):
    def test_search_sanitizes_results_and_pins_revision(self):
        captured=[]
        def open_fake(request, timeout):
            captured.append((request.full_url,timeout))
            return Response([{'id':'Org/Model','sha':'a'*40,'downloads':99,'gated':False}, {'id':'invalid id','sha':'b'*40}, {'id':'Org/Unpinned','sha':'main'}])
        found=search_models('qwen & other',open_fake)
        self.assertEqual(found,[{'id':'Org/Model','revision':'a'*40,'downloads':99,'gated':False}])
        url=urlparse(captured[0][0]);self.assertEqual(url.netloc,'huggingface.co')
        self.assertEqual(parse_qs(url.query)['search'],['qwen & other'])
        self.assertEqual(captured[0][1],8)

    def test_invalid_query_is_rejected_without_network(self):
        with self.assertRaises(ValueError): search_models('x',lambda *args: self.fail('network called'))
        with self.assertRaises(ValueError): search_models('x'*101,lambda *args: self.fail('network called'))
