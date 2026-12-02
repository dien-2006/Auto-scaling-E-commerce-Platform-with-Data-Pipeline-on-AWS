"""Offline scope checks; never contact AWS, Kubernetes or Docker."""
import contextlib
import importlib.util
import io
from pathlib import Path
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "aws/run-dev-task.py"
SPEC = importlib.util.spec_from_file_location("state_metrics_task", SOURCE)
task = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(task)


class StateMetricsTaskTests(unittest.TestCase):
    def test_repair_only_moves_collector_without_reinstalling_monitoring_or_reading_secrets(self):
        # Inline the actual helper for inspection; neither it nor SSM executes.
        def inline(source, destination):
            self.assertEqual(source.name, "place-state-metrics-dev.sh")
            return source.read_text()

        with patch.object(task, "aws", return_value={"Account": "858525799322"}) as aws, \
                patch.object(task, "instances", return_value=["i-control"]), \
                patch.object(task, "extract", side_effect=inline), \
                patch.object(task, "submit") as submit, \
                patch("sys.argv", ["task", "state-metrics"]):
            self.assertEqual(task.main(), 0)
        self.assertEqual(aws.call_count, 1)
        submit.assert_called_once()
        ids, script = submit.call_args.args
        self.assertEqual(ids, ["i-control"])
        self.assertIn("patch deployment monitoring-kube-state-metrics", script)
        self.assertIn('"node-role.kubernetes.io/control-plane":""', script)
        for forbidden in ("helm upgrade", "rollout restart", "get-parameter", "create secret",
                          "kubectl delete", "delete pvc", "stop-instances", "psql"):
            self.assertNotIn(forbidden, script)

    def test_wrong_account_never_discovers_or_submits(self):
        with patch.object(task, "aws", return_value={"Account": "000000000000"}), \
                patch.object(task, "instances") as instances, \
                patch.object(task, "submit") as submit, \
                patch("sys.argv", ["task", "state-metrics"]), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(task.main(), 1)
        instances.assert_not_called()
        submit.assert_not_called()

    def test_missing_or_ambiguous_control_plane_never_submits(self):
        for ids in ([], ["i-first", "i-second"]):
            with self.subTest(ids=ids), \
                    patch.object(task, "aws", return_value={"Account": "858525799322"}), \
                    patch.object(task, "instances", return_value=ids), \
                    patch.object(task, "extract") as extract, \
                    patch.object(task, "submit") as submit, \
                    patch("sys.argv", ["task", "state-metrics"]), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(task.main(), 1)
                extract.assert_not_called()
                submit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
