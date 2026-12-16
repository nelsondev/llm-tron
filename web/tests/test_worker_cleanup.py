import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class WorkerCleanupTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        spec=importlib.util.spec_from_file_location('cleanup_worker',Path(__file__).resolve().parents[2]/'worker/nvidia/runner.py')
        self.runner=importlib.util.module_from_spec(spec)
        with patch.dict(os.environ,{'LLM_TRON_URL':'http://localhost'}): spec.loader.exec_module(self.runner)
        self.runner.WORK=self.root; self.runner.ACTIVE=self.root/'active-attempt.json'

    def tearDown(self): self.temp.cleanup()

    def test_only_terminal_requested_attempts_are_removed_and_acknowledged(self):
        runs=self.root/'runs'; (runs/'1').mkdir(parents=True); (runs/'2').mkdir(); (runs/'3').mkdir()
        (runs/'1'/'job.json').write_text('private'); (runs/'2'/'job.json').write_text('active')
        self.runner.ACTIVE.write_text(json.dumps({'attempt_id':2}))
        with patch.object(self.runner,'post') as post:
            self.runner.cleanup_attempts([1,2,'3',-1])
        self.assertFalse((runs/'1').exists()); self.assertTrue((runs/'2').exists()); self.assertTrue((runs/'3').exists())
        post.assert_called_once_with('/api/v1/worker/cleanup',{'attempts':[1]})

    def test_tasks_preserve_active_and_acknowledge_removed_directories(self):
        tasks=self.root/'tasks'; (tasks/'5').mkdir(parents=True); (tasks/'6').mkdir()
        (tasks/'5'/'result.json').write_text('private')
        (self.root/'active-task.json').write_text(json.dumps({'id':6}))
        with patch.object(self.runner,'post') as post: self.runner.cleanup_tasks([5,6])
        self.assertFalse((tasks/'5').exists()); self.assertTrue((tasks/'6').exists())
        post.assert_called_once_with('/api/v1/worker/cleanup',{'tasks':[5]})

    def test_symlinked_runs_directory_is_not_followed(self):
        outside=self.root/'other'; (outside/'1').mkdir(parents=True); (self.root/'runs').symlink_to(outside,target_is_directory=True)
        with patch.object(self.runner,'post') as post: self.runner.cleanup_attempts([1])
        self.assertTrue((outside/'1').exists()); post.assert_not_called()


if __name__=='__main__': unittest.main()
