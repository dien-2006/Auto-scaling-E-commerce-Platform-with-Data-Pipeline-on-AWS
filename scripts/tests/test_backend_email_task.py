"""Offline checks: backend image rollout updates runtime config, never SQL/frontend."""
import contextlib
import importlib.util
import io
from pathlib import Path
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "aws/run-dev-task.py"
SPEC = importlib.util.spec_from_file_location("backend_email_task", SOURCE)
task = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(task)


class BackendEmailTaskTests(unittest.TestCase):
    def test_backend_rollout_uses_ssm_reference_not_secret_values_or_stale_manifest(self):
        def aws(*args):
            if args[:2] == ("sts", "get-caller-identity"):
                return {"Account": "858525799322"}
            self.assertEqual(args[:2], ("ecr", "describe-images"))
            self.assertIn("ecommerce/dev/backend", args)
            return {"imageDetails": [{}]}
        with patch.object(task, "aws", side_effect=aws), \
                patch.object(task, "instances", return_value=["i-control"]), \
                patch.object(task, "submit") as submit, \
                patch("sys.argv", ["task", "backend-image", "--tag", "dev-brevo-test"]):
            self.assertEqual(task.main(), 0)
        script = submit.call_args.args[1]
        self.assertIn("/ecommerce/dev/application/backend-env", script)
        self.assertIn("create secret generic coco-backend-secret", script)
        self.assertIn("set image deployment/coco-backend backend=", script)
        self.assertIn("rollout status deployment/coco-backend", script)
        for forbidden in ("application.yaml", "psql", "deployment/coco-frontend", "MARKETPLACE_BREVO_API_KEY="):
            self.assertNotIn(forbidden, script)

    def test_invalid_tag_cannot_submit_a_command(self):
        with patch.object(task, "aws", return_value={"Account": "858525799322"}), \
                patch.object(task, "submit") as submit, \
                patch("sys.argv", ["task", "backend-image", "--tag", "bad;tag"]), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(task.main(), 1)
        submit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
