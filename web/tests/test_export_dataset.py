import io
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from llmtron.store import database, canonical
from llmtron.export_dataset import export_version

class ExportDatasetTest(unittest.TestCase):
    def test_frozen_splits_and_provenance_exclude_test_and_working_edits(self):
        with tempfile.TemporaryDirectory() as tmp, database(Path(tmp)/'test.sqlite3') as db:
            pid=db.execute("INSERT INTO projects(name,description,task_type) VALUES ('test','','text')").lastrowid
            db.execute("INSERT INTO project_context(project_id,details,system_prompt,output_schema) VALUES (?,'{}','current prompt','{}')",(pid,))
            vid=db.execute("INSERT INTO versions(project_id,name,seed,sha256) VALUES (?,'v','42','digest')",(pid,)).lastrowid
            for n,split in enumerate(('train','valid','test'),1):
                eid=db.execute("INSERT INTO examples(project_id,input,output,label_origin,review_state) VALUES (?,?,'edited','model-assisted','unreviewed')",(pid,split,)).lastrowid
                item={'id':eid,'input':split,'output':'original','label_origin':'model-assisted','review_state':'unreviewed','group_key':str(n)}
                db.execute('INSERT INTO version_examples VALUES (?,?,?,?)',(vid,eid,split,canonical(item)))
                db.execute('INSERT INTO example_sources VALUES (?,?,?,?)',(eid,'source'+str(n),split,canonical({'label_provenance':{'method':'model-generated'},'provenance':{'license':'example'}})))
            db.execute("INSERT INTO heldout_examples(project_id,source_id,input,source_record) VALUES (?,'heldout','PRIVATE TEST','{}')",(pid,))
            data=export_version(db,pid,vid)
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                self.assertEqual(set(z.namelist()),{'train.jsonl','validation.jsonl','manifest.json','README.txt'})
                train=[json.loads(line) for line in z.read('train.jsonl').decode().splitlines()]
                self.assertEqual(train[0]['output'],'original'); self.assertEqual(train[0]['source']['label_provenance']['method'],'model-generated')
                manifest=json.loads(z.read('manifest.json'));self.assertEqual(manifest['counts'],{'train':1,'valid':1});self.assertEqual(manifest['system_prompt'],'current prompt')
                self.assertEqual(manifest['files_sha256']['train.jsonl'],hashlib.sha256(z.read('train.jsonl')).hexdigest())
                self.assertNotIn(b'PRIVATE TEST',b''.join(z.read(name) for name in z.namelist()))
                self.assertNotIn(b'source3',b''.join(z.read(name) for name in z.namelist()))
            with self.assertRaises(LookupError): export_version(db,pid,vid+100)
