"""Offline Terraform-plan guards. Never invokes AWS, Terraform or Kubernetes."""

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("image_cors", ROOT / "scripts/aws/sync-image-cors-dev.py")
cors = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cors)
ORIGIN = "http://www.ngocdien2312006.id.vn"


def example(actions=None):
    rule = {"id": "browser-image-upload", "allowed_origins": [ORIGIN, "http://localhost:3001"],
            "allowed_methods": ["POST", "GET", "HEAD"], "allowed_headers": ["content-type"],
            "expose_headers": ["ETag"], "max_age_seconds": 3600}
    return {
        "resource_changes": [{"address": cors.TARGET, "mode": "managed",
                              "change": {"actions": actions or ["update"]}}],
        "planned_values": {"root_module": {"child_modules": [{"resources": [
            {"address": cors.TARGET, "values": {"bucket": cors.BUCKET, "cors_rule": [rule]}}
        ]}]}},
    }


class ImageCorsTests(unittest.TestCase):
    def test_scoped_update_and_noop_are_accepted(self):
        changed, rule = cors.validate_plan(example(), [ORIGIN])
        self.assertTrue(changed)
        self.assertIn(ORIGIN, rule["allowed_origins"])
        self.assertFalse(cors.validate_plan(example(["no-op"]), [ORIGIN])[0])

    def test_other_resources_deletions_and_replacements_are_rejected(self):
        for address, actions in [
            ("module.database.aws_db_instance.main", ["update"]),
            ("module.kubernetes.aws_instance.control_plane", ["create"]),
            (cors.TARGET, ["delete"]), (cors.TARGET, ["delete", "create"]),
        ]:
            plan = example()
            plan["resource_changes"].append({"address": address, "mode": "managed",
                                              "change": {"actions": actions}})
            with self.assertRaises(ValueError):
                cors.validate_plan(plan, [ORIGIN])

    def test_missing_origin_wrong_bucket_and_wildcards_are_rejected(self):
        for change in ["missing", "bucket", "wildcard"]:
            plan = example()
            values = plan["planned_values"]["root_module"]["child_modules"][0]["resources"][0]["values"]
            if change == "bucket":
                values["bucket"] = "other-bucket"
            else:
                values["cors_rule"][0]["allowed_origins"] = ["*" if change == "wildcard"
                                                            else "http://localhost:3001"]
            with self.assertRaises(ValueError):
                cors.validate_plan(plan, [ORIGIN])

    def test_origin_and_readback_must_match_exactly(self):
        for invalid in ["*", "http://*.example.com", "https://example.com/path",
                        "http://user:pass@example.com", "https://example.com:bad"]:
            with self.assertRaises(ValueError):
                cors.origin(invalid)
        _, rule = cors.validate_plan(example(), [ORIGIN])
        actual = {"CORSRules": [{"ID": rule["id"], "AllowedOrigins": rule["allowed_origins"],
                  "AllowedMethods": rule["allowed_methods"], "AllowedHeaders": ["content-type"],
                  "ExposeHeaders": ["ETag"], "MaxAgeSeconds": 3600}]}
        cors.verify_readback(actual, rule)
        actual["CORSRules"][0]["AllowedOrigins"] = ["https://www.ngocdien2312006.id.vn"]
        with self.assertRaises(ValueError):
            cors.verify_readback(actual, rule)

    def test_apply_requires_a_valid_plan_and_then_reads_s3(self):
        for valid in [True, False]:
            plan = example()
            if not valid:
                plan["resource_changes"].append({"address": "other", "mode": "managed",
                                                "change": {"actions": ["delete"]}})
            commands, aws_calls = [], []

            def run(command, **kwargs):
                commands.append(command)
                if "workspace" in command:
                    return "default\n"
                if "show" in command:
                    return json.dumps(plan)

            def aws(*args):
                aws_calls.append(args)
                if args[:2] == ("sts", "get-caller-identity"):
                    return {"Account": cors.ACCOUNT}
                rule = cors.validate_plan(example(), [ORIGIN])[1]
                return {"CORSRules": [{"ID": rule["id"], "AllowedOrigins": rule["allowed_origins"],
                          "AllowedMethods": rule["allowed_methods"], "AllowedHeaders": ["content-type"],
                          "ExposeHeaders": ["ETag"], "MaxAgeSeconds": 3600}]}

            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                target = root / "k8s/overlays/dev/web-origins.json"
                target.parent.mkdir(parents=True)
                target.write_text(json.dumps([ORIGIN]))
                with patch.object(cors, "ROOT", root), patch.object(cors, "run", side_effect=run), \
                        patch.object(cors, "aws", side_effect=aws), \
                        patch("sys.argv", ["sync", "--apply"]), \
                        contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(cors.main(), 0 if valid else 1)
            self.assertEqual(any("apply" in command for command in commands), valid)
            self.assertEqual(any(args[:2] == ("s3api", "get-bucket-cors") for args in aws_calls), valid)


if __name__ == "__main__":
    unittest.main()
