"""Offline deployment boundary checks; never contact AWS or PostgreSQL."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("schema_task", ROOT / "scripts/aws/run-dev-task.py")
task = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(task)


class SchemaTaskTests(unittest.TestCase):
    def task_script(self, mode):
        with patch.object(task, "aws", return_value={"Account": "858525799322"}), \
                patch.object(task, "instances", return_value=["i-control"]), \
                patch.object(task, "submit") as submit, \
                patch("sys.argv", ["task", mode]):
            self.assertEqual(task.main(), 0)
        return submit.call_args.args[1]

    def test_fix_changes_only_backend_flags_and_validates_every_pod(self):
        script = self.task_script("schema-compat")
        self.assertIn("MARKETPLACE_LEGACY_SCHEMA=true MARKETPLACE_CHECKOUT_OPTIONS_ENABLED=false", script)
        self.assertIn("rollout status deployment/coco-backend", script)
        self.assertIn("for COCO_BACKEND_POD in $COCO_BACKEND_PODS", script)
        self.assertIn('not p["metadata"].get("deletionTimestamp")', script)
        self.assertIn('c.get("type") == "Ready" and c.get("status") == "True"', script)
        for forbidden in ("set image", "deployment/coco-frontend", "put-parameter", "create secret", "psql"):
            self.assertNotIn(forbidden, script)

    def test_status_has_no_deployment_mutation(self):
        script = self.task_script("schema-status")
        self.assertIn("kubectl -n coco exec -i", script)
        for forbidden in ("set env", "rollout", "set image", "apply -f", "delete "):
            self.assertNotIn(forbidden, script)

    def test_rebuild_overlay_matches_existing_schema(self):
        overlay = (ROOT / "k8s/overlays/dev/kustomization.yaml").read_text()
        self.assertIn("MARKETPLACE_LEGACY_SCHEMA=true", overlay)
        self.assertIn("MARKETPLACE_CHECKOUT_OPTIONS_ENABLED=false", overlay)


if __name__ == "__main__":
    unittest.main()
