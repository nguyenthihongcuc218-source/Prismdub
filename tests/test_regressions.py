"""Offline regressions; all writable application paths point at temporary data."""
import json
import logging
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from yanyi_app import paths

_sandbox = tempfile.TemporaryDirectory()
with patch.object(paths, "app_dir", return_value=Path(_sandbox.name)):
    from yanyi_app import jobs, ready_assets, server


def tearDownModule():
    logging.shutdown()
    _sandbox.cleanup()


class QueueRegressionTests(unittest.TestCase):
    def setUp(self):
        self.manager = jobs.JobManager.__new__(jobs.JobManager)
        self.manager._lock = threading.RLock()
        self.manager.jobs = {}
        self.manager.queue = []
        self.manager.active = set()
        self.manager._cancel = {}
        self.manager._last_progress_save = 0.0
        self.manager._persist_unlocked = Mock()
        self.manager._dispatch = Mock()
        self.manager._maybe_announce_wipe_batch = Mock()

    def add_job(self, phase="dubbing", **fields):
        row = {"id": "test", "mode": "local_dub", "phase": phase, "percent": 0,
               "_payload": {}, "logs": [], **fields}
        self.manager.jobs["test"] = row
        return row

    def test_progress_burst_is_coalesced_but_phase_saved(self):
        self.add_job()
        with patch.object(jobs.time, "monotonic", return_value=10.0):
            for percent in range(100):
                self.manager._update("test", percent=percent, message="working")
            self.assertEqual(self.manager._persist_unlocked.call_count, 1)
            self.assertEqual(len(self.manager.jobs["test"]["logs"]), 1)
            self.manager._update("test", phase="awaiting_edit")
            self.assertEqual(self.manager._persist_unlocked.call_count, 2)
        self.assertEqual(self.manager.jobs["test"]["percent"], 99)

    def test_recovery_metadata_always_saved(self):
        self.add_job()
        with patch.object(jobs.time, "monotonic", return_value=10.0):
            self.manager._update("test", percent=12)
            self.manager._update("test", task_id="paid-cloud-task")
        self.assertEqual(self.manager._persist_unlocked.call_count, 2)

    def test_retry_and_resume_clear_cancellation_and_save_queue(self):
        source = Path(_sandbox.name) / "source.mp4"
        source.touch()
        for method, phase in (("retry_job", "failed"), ("resume_job", "paused")):
            with self.subTest(method=method):
                self.manager.queue.clear()
                self.add_job(phase, _payload={"file_path": str(source)})
                self.manager._cancel_flag("test").set()
                getattr(self.manager, method)("test")
                self.assertFalse(self.manager._is_cancelled("test"))
                self.assertEqual(self.manager.queue, ["test"])
                self.manager._persist_unlocked.assert_called()

    def test_uncaught_worker_exception_releases_slot_and_marks_failure(self):
        self.add_job()
        self.manager.active.add("test")
        self.manager._run_local_dub = Mock(side_effect=RuntimeError("unexpected"))
        with patch.object(jobs.traceback, "print_exc"):
            self.manager._run_item("test")
        self.assertEqual(self.manager.jobs["test"]["phase"], "failed")
        self.assertFalse(self.manager.active)
        self.manager._dispatch.assert_called_once()

    def test_downloading_counts_as_active(self):
        self.add_job("downloading")
        self.assertEqual(self.manager.snapshot()["active"], 1)

    def test_restore_handles_legacy_mode_and_invalid_payload(self):
        saved = Path(_sandbox.name) / "restore.json"
        saved.write_text(json.dumps([
            {"id": "legacy", "mode": "extract_wipe", "phase": "wiping", "_payload": None},
            {"id": "edit", "mode": "local_dub", "phase": "awaiting_edit", "_payload": []},
        ]), encoding="utf-8")
        with patch.object(jobs, "JOBS_PATH", saved):
            self.manager._restore()
        self.assertEqual(self.manager.jobs["legacy"]["mode"], "wipe")
        self.assertEqual(self.manager.jobs["legacy"]["phase"], "failed")
        self.assertEqual(self.manager.jobs["edit"]["phase"], "awaiting_edit")
        self.assertEqual(self.manager.jobs["edit"]["_payload"], {})

    def test_editing_asset_is_not_reclaimed(self):
        row = {"id": "asset", "status": "submitted", "dub_job_id": "test"}
        with patch.object(ready_assets, "_load", return_value=[row]), patch.object(ready_assets, "_save") as save:
            changed = ready_assets.reclaim_stale_submitted([{"id": "test", "phase": "awaiting_edit"}])
        self.assertEqual(changed, 0)
        self.assertEqual(row["status"], "submitted")
        save.assert_not_called()


class ApiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(server, "_warmup_canvas"):
            cls.client = server.create_app().test_client()

    def test_read_endpoints_with_empty_isolated_data(self):
        for endpoint in ("/", "/api/job", "/api/ready-assets", "/api/bootstrap"):
            with self.subTest(endpoint=endpoint):
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, 200, response.data[:200])
                if endpoint.startswith("/api/"):
                    self.assertIsInstance(response.get_json(), dict)
                response.close()


if __name__ == "__main__":
    unittest.main()
