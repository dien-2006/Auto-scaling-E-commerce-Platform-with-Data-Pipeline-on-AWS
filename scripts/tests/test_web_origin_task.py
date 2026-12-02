"""Offline checks for domain configuration; no live AWS/HTTP/Kubernetes calls."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("web_origin_task", ROOT / "scripts/aws/run-dev-task.py")
task = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(task)


class WebOriginTests(unittest.TestCase):
    def test_domain_is_exact_and_present_for_both_services_on_rebuild(self):
        origins = json.loads((ROOT / "k8s/overlays/dev/web-origins.json").read_text())
        self.assertEqual(origins, ["http://www.ngocdien2312006.id.vn"])
        overlay = (ROOT / "k8s/overlays/dev/kustomization.yaml").read_text()
        setting = "MARKETPLACE_ADDITIONAL_ORIGINS=" + json.dumps(origins, separators=(",", ":"))
        self.assertEqual(overlay.count(setting), 2)
        terraform = (ROOT / "terraform/environments/dev/main.tf").read_text()
        self.assertIn("../../../k8s/overlays/dev/web-origins.json", terraform)

    def test_task_changes_both_services_without_images_secrets_or_sql(self):
        with patch.object(task, "aws", return_value={"Account": "858525799322"}), \
                patch.object(task, "instances", return_value=["i-control"]), \
                patch.object(task, "sync_image_cors") as cors, \
                patch.object(task, "submit") as submit, \
                patch("sys.argv", ["task", "web-origin"]):
            self.assertEqual(task.main(), 0)
        cors.assert_called_once_with()
        script = submit.call_args.args[1]
        command = next(line for line in script.splitlines() if "set env" in line)
        args = shlex.split(command)
        self.assertIn("deployment/coco-backend", args)
        self.assertIn("deployment/coco-frontend", args)
        self.assertIn('MARKETPLACE_ADDITIONAL_ORIGINS=["http://www.ngocdien2312006.id.vn"]', args)
        for forbidden in ("psql", "set image", "get-parameter", "create secret", "apply -f"):
            self.assertNotIn(forbidden, script)

    def test_wildcard_and_path_origins_cannot_submit(self):
        for origin in ("http://*.example.com", "http://example.com/login", "http://user:pass@example.com"):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                target = root / "k8s/overlays/dev/web-origins.json"
                target.parent.mkdir(parents=True)
                target.write_text(json.dumps([origin]))
                with patch.object(task, "ROOT", root), \
                        patch.object(task, "aws", return_value={"Account": "858525799322"}), \
                        patch.object(task, "submit") as submit, \
                        patch("sys.argv", ["task", "web-origin"]), \
                        contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(task.main(), 1)
                submit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
