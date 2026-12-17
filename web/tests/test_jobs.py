import tempfile
import unittest
from pathlib import Path
from llmtron.store import database, create_version
from llmtron.jobs import install, queue_run, claim_next, update_attempt, cancel_run, JobConflict


class JobsTest(unittest.TestCase):
    def test_repeated_schema_checks_do_not_open_a_write_transaction(self):
        from llmtron import tasks, optimization
        with tempfile.TemporaryDirectory() as tmp, database(Path(tmp)/'test.db') as db:
            install(db); tasks.install(db); optimization.install(db); db.commit()
            install(db); tasks.install(db); optimization.install(db)
            self.assertFalse(db.in_transaction)

    def test_claim_is_single_and_excludes_held_out_test(self):
        with tempfile.TemporaryDirectory() as tmp, database(Path(tmp) / 'test.db') as db:
            install(db)
            pid = db.execute("INSERT INTO projects(name,description,task_type) VALUES ('test','','text')").lastrowid
            for i in range(8):
                db.execute("INSERT INTO examples(project_id,input,output,label_origin,review_state) VALUES (?, ?, 'output', 'human', 'reviewed')", (pid, str(i)))
            vid = create_version(db, pid, {'name': 'v', 'seed': '42'})
            rid = db.execute("INSERT INTO runs(project_id,version_id,name,base_model,config,status) VALUES (?,?,'test','model','{}','draft')", (pid, vid)).lastrowid
            queue_run(db, pid, rid)
            db.commit()
            job = claim_next(db)
            db.commit()
            self.assertEqual({x['split'] for x in job['dataset']}, {'train', 'valid'})
            self.assertIsNone(claim_next(db))
            db.commit()
            with self.assertRaises(PermissionError):
                update_attempt(db, job['attempt_id'], 'wrong', 'running')
            update_attempt(db, job['attempt_id'], job['lease'], 'running')
            cancel_run(db, pid, rid)
            with self.assertRaises(JobConflict):
                update_attempt(db, job['attempt_id'], job['lease'], 'completed')
            update_attempt(db, job['attempt_id'], job['lease'], 'cancelled')
            self.assertEqual(db.execute('SELECT status FROM runs WHERE id=?', (rid,)).fetchone()['status'], 'cancelled')
