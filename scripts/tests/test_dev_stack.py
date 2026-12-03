"""Offline checks: mocks only; never call AWS, Terraform, Docker or SQL."""
import contextlib
import importlib.util
import io
import json
import subprocess
import copy
from pathlib import Path
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "aws/dev-stack.py"
SPEC = importlib.util.spec_from_file_location("dev_stack_test", SOURCE)
stack = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(stack)


class DevStackTests(unittest.TestCase):
    def test_destroy_accepts_only_state_managed_db_access_instance(self):
        node = {"InstanceId": "i-access", "Tags": [{"Key": "Name", "Value": "ecommerce-dev-db-access"}]}
        state = [{"type": "aws_instance", "address": "aws_instance.db_access", "values": {"id": "i-access"}}]
        self.assertEqual(stack.compute_ids_to_stop([node], state), ["i-access"])
        for wrong_state in ([], [{**state[0], "values": {"id": "i-other"}}],
                            [{**state[0], "address": "aws_instance.unrelated"}]):
            with self.subTest(state=wrong_state), self.assertRaises(stack.Failure):
                stack.compute_ids_to_stop([node], wrong_state)

    def test_destroy_refuses_another_manual_host_even_with_db_access_in_state(self):
        state = [{"type": "aws_instance", "address": "aws_instance.db_access", "values": {"id": "i-access"}}]
        nodes = [{"InstanceId": "i-worker", "Tags": [{"Key": "Name", "Value": "ecommerce-dev-worker"}]},
                 {"InstanceId": "i-manual", "Tags": [{"Key": "Name", "Value": "unrelated"}]}]
        with self.assertRaises(stack.Failure):
            stack.compute_ids_to_stop(nodes, state)

    def test_resume_checks_docker_only_when_image_build_is_pending(self):
        for done, expected in (([], True), (["images"], False)):
            record = {"mode": "building", "done": done, "sql_sha256": "same"}
            with self.subTest(done=done), patch.object(stack, "DISPLAY", None), \
                    patch.object(stack, "preflight_rebuild") as preflight, \
                    patch.object(stack, "tf", return_value="{}"), \
                    patch.object(stack, "sql_digest", return_value="same"), \
                    patch.object(stack, "stage", side_effect=stack.Failure("stop before any stage")), \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaises(stack.Failure):
                stack.up(record)
            preflight.assert_called_once_with(check_docker=expected)

    def test_rds_tunnel_uses_only_healthy_online_worker_in_current_vpc(self):
        def aws(*args):
            if args[:2] == ("autoscaling", "describe-auto-scaling-groups"):
                return {"AutoScalingGroups": [{"Tags": [{"Key": "k8s.io/cluster-autoscaler/" + stack.CLUSTER,
                                                         "Value": "owned"}], "Instances": [
                    {"InstanceId": "i-worker", "LifecycleState": "InService", "HealthStatus": "Healthy"},
                    {"InstanceId": "i-unhealthy", "LifecycleState": "InService", "HealthStatus": "Unhealthy"},
                ]}]}
            if args[:2] == ("ec2", "describe-instances"):
                self.assertIn("Name=vpc-id,Values=vpc-abc", args)
                self.assertIn("Name=tag:Name,Values=ecommerce-dev-worker", args)
                return {"Reservations": [{"Instances": [{"InstanceId": "i-worker"},
                                                         {"InstanceId": "i-other"},
                                                         {"InstanceId": "i-unhealthy"}]}]}
            if args[:2] == ("ssm", "describe-instance-information"):
                filters = json.loads(args[args.index("--filters") + 1])
                self.assertEqual(filters[0]["Values"], ["i-worker"])
                return {"InstanceInformationList": [{"InstanceId": "i-worker", "PingStatus": "Online"}]}
            raise AssertionError(args[:2])
        def wait(description, check, seconds=1800):
            self.assertTrue(check())
        with patch.object(stack, "aws", side_effect=aws), patch.object(stack, "output", return_value="vpc-abc"), \
                patch.object(stack, "wait_until", side_effect=wait), patch.object(stack, "control_plane") as cp:
            self.assertEqual(stack.rds_tunnel_target(), "i-worker")
        cp.assert_not_called()

    def test_rds_auth_failure_is_reported_without_repeating_credentials(self):
        with self.assertRaises(stack.Failure) as failure:
            stack.check_rds_probe_error('password authentication failed: private-password user-private')
        self.assertNotIn("private-password", str(failure.exception))
        self.assertNotIn("user-private", str(failure.exception))
        stack.check_rds_probe_error("connection refused")  # Transient: wait for tunnel.

    def test_dependency_cleanup_refuses_non_dev_vpc_before_writes(self):
        def aws(*args):
            self.assertEqual(args[:2], ("ec2", "describe-vpcs"))
            return {"Vpcs": [{"Tags": [{"Key": "Environment", "Value": "prod"}]}]}
        with patch.object(stack, "aws", side_effect=aws), self.assertRaises(stack.Failure):
            stack.destroy_dependencies({"mode": "destroying", "vpc": "vpc-abc"})

    def test_cloudfront_with_other_origin_is_not_changed(self):
        with self.assertRaises(stack.Failure):
            stack.validate_image_distribution({
                "Comment": "ecommerce-dev verified product images and shop logos",
                "Origins": {"Items": [{"OriginAccessControlId": "owned", "DomainName": "other-bucket.s3.amazonaws.com"}]},
            }, {"owned"})

    def test_dependency_cleanup_waits_for_parents_and_uses_new_cloudfront_etag(self):
        arn = f"arn:aws:elasticloadbalancing:{stack.REGION}:{stack.ACCOUNT}:loadbalancer/app/ecommerce-dev-alb/abc"
        config = {"Enabled": True, "Comment": "ecommerce-dev verified product images and shop logos",
                  "CallerReference": "keep-this", "Origins": {"Quantity": 1, "Items": [{
                      "OriginAccessControlId": "oac-dev",
                      "DomainName": f"ecommerce-dev-product-images-{stack.ACCOUNT}-{stack.REGION}.s3.{stack.REGION}.amazonaws.com",
                      "CustomHeaders": {"Items": [{"HeaderName": "x-private", "HeaderValue": "private-content"}]},
                  }]}}
        inventory = {"vpc": "vpc-abc", "oac_ids": ["oac-dev"],
                     "nats": [{"NatGatewayId": "nat-dev", "State": "available",
                               "NatGatewayAddresses": [{"NetworkInterfaceId": "eni-dev"}]}],
                     "albs": [{"LoadBalancerArn": arn}], "distributions": [{"Id": "distribution-dev"}]}
        calls, reads, waits = [], [], []
        def aws(*args):
            calls.append(args)
            op = args[:2]
            if op == ("ec2", "delete-nat-gateway") or op == ("elbv2", "delete-load-balancer"):
                return {}
            if op == ("ec2", "describe-nat-gateways"):
                return {"NatGateways": [{"NatGatewayId": "nat-dev", "State": "deleted"}]}
            if op == ("elbv2", "describe-load-balancers"):
                return {"LoadBalancers": []}
            if op == ("ec2", "describe-network-interfaces"):
                return {"NetworkInterfaces": []}
            if op == ("cloudfront", "get-distribution-config"):
                value = copy.deepcopy(config)
                value["Enabled"] = not bool(reads)
                reads.append(True)
                return {"DistributionConfig": value, "ETag": "etag-new" if len(reads) > 1 else "etag-old"}
            if op == ("cloudfront", "update-distribution"):
                self.assertIn("etag-old", args)
                path = Path(args[args.index("--distribution-config") + 1].removeprefix("file://"))
                self.assertEqual(json.loads(path.read_text()), {**config, "Enabled": False})
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                return {}
            if op == ("cloudfront", "get-distribution"):
                return {"Distribution": {"Status": "Deployed", "DistributionConfig": {"Enabled": False}}}
            if op == ("cloudfront", "delete-distribution"):
                self.assertEqual(args[-2:], ("--if-match", "etag-new"))
                return {}
            if op == ("cloudfront", "list-distributions"):
                return {"DistributionList": {"Items": []}}
            raise AssertionError(op)
        def wait(description, check, seconds=1800):
            self.assertTrue(check())
            waits.append(description)
        output = io.StringIO()
        record = {"mode": "destroying", "vpc": "vpc-abc"}
        with patch.object(stack, "destroy_dependencies", return_value=inventory), \
                patch.object(stack, "aws", side_effect=aws), patch.object(stack, "wait_until", side_effect=wait), \
                patch.object(stack, "save"), contextlib.redirect_stdout(output):
            stack.cleanup_destroy_dependencies(record)
        ops = [call[:2] for call in calls]
        self.assertLess(ops.index(("ec2", "describe-nat-gateways")), ops.index(("elbv2", "delete-load-balancer")))
        self.assertLess(ops.index(("cloudfront", "get-distribution")), ops.index(("cloudfront", "delete-distribution")))
        self.assertNotIn(("ec2", "disassociate-address"), ops)
        self.assertNotIn(("ec2", "delete-network-interface"), ops)
        self.assertEqual(record["dependency_eni_ids"], ["eni-dev"])
        self.assertTrue(any("managed ENIs" in message for message in waits))
        self.assertNotIn("private-content", output.getvalue())

    def test_timeout_stops_with_safe_message_without_dumping_captured_output(self):
        with patch.object(stack.subprocess, "run", side_effect=subprocess.TimeoutExpired(
                ["docker", "info"], 30, output="private-output", stderr="private-error")), \
                self.assertRaises(stack.Failure) as failure:
            stack.run(["docker", "info"], capture=True, timeout=30)
        self.assertIn("30s", str(failure.exception))
        self.assertNotIn("private-output", str(failure.exception))
        self.assertNotIn("private-error", str(failure.exception))

    def test_destroy_requires_explicit_data_deletion_before_any_command(self):
        with patch("sys.argv", ["dev-stack.py", "destroy"]), \
                patch.object(stack, "aws") as aws, \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            stack.main()
        aws.assert_not_called()

    def test_create_plan_refuses_replacement_update_or_delete(self):
        for actions in (["delete"], ["update"], ["delete", "create"], ["create", "delete"]):
            with self.subTest(actions=actions), self.assertRaises(stack.Failure):
                stack.validate_plan({"resource_changes": [{"address": "db", "change": {"actions": actions}}]}, False)
        stack.validate_plan({"resource_changes": [{"address": "db", "change": {"actions": ["create"]}}]}, False)

    def test_destroy_plan_cannot_create_or_update_anything(self):
        for actions in (["create"], ["update"], ["delete", "create"]):
            with self.subTest(actions=actions), self.assertRaises(stack.Failure):
                stack.validate_plan({"resource_changes": [{"address": "db", "change": {"actions": actions}}]}, True)

    def test_up_refuses_existing_stack_without_its_generation(self):
        with patch.object(stack, "preflight_rebuild"), \
                patch.object(stack, "tf", return_value=json.dumps({"values": {"root_module": {
                    "resources": [{"mode": "managed", "type": "aws_db_instance"}]
                }}})), patch.object(stack, "stage") as stage, self.assertRaises(stack.Failure):
            stack.up({})
        stage.assert_not_called()

    def test_up_refuses_incomplete_destroy_even_if_terraform_state_is_empty(self):
        with patch.object(stack, "preflight_rebuild"), patch.object(stack, "tf", return_value="{}"), \
                patch.object(stack, "stage") as stage, self.assertRaises(stack.Failure):
            stack.up({"mode": "destroying"})
        stage.assert_not_called()

    def test_wrong_rds_generation_stops_before_secret_tunnel_or_sql(self):
        with patch.object(stack, "aws", return_value={"DBInstances": [{"DbiResourceId": "new-id"}]}), \
                patch.object(stack, "run") as run, patch.object(stack.subprocess, "Popen") as tunnel, \
                self.assertRaises(stack.Failure):
            stack.import_new_database({"rds_resource_id": "old-id"})
        run.assert_not_called()
        tunnel.assert_not_called()

    def test_only_exact_cluster_csi_volumes_in_project_namespaces_are_owned(self):
        tags = {"kubernetes.io/cluster/" + stack.CLUSTER: "owned", "ebs.csi.aws.com/cluster": "true",
                "kubernetes.io/created-for/pvc/namespace": "monitoring"}
        volume = {"AvailabilityZone": "ap-southeast-1a", "Tags": [{"Key": k, "Value": v} for k, v in tags.items()]}
        self.assertTrue(stack.owned_volume(volume))
        for key in tags:
            bad = {**volume, "Tags": [t for t in volume["Tags"] if t["Key"] != key]}
            self.assertFalse(stack.owned_volume(bad))
        self.assertFalse(stack.owned_volume({**volume, "AvailabilityZone": "us-east-1a"}))

    def test_s3_cleanup_deletes_versions_and_markers_before_current_objects(self):
        bucket = sorted(stack.BUCKETS)[0]
        pages = [
            {},
            {"Versions": [{"Key": "logo/1.png", "VersionId": "old"}],
             "DeleteMarkers": [{"Key": "logo/1.png", "VersionId": "marker"}]},
            {}, {}, {},
        ]
        with patch.object(stack, "aws", side_effect=pages), \
                patch.object(stack, "delete_objects", return_value={}) as delete:
            stack.empty_bucket(bucket)
        self.assertEqual(delete.call_args.args, (bucket, [
            {"Key": "logo/1.png", "VersionId": "old"}, {"Key": "logo/1.png", "VersionId": "marker"}]))

    def test_delete_payload_uses_private_file_and_expected_owner(self):
        def aws(*args):
            self.assertIn(stack.ACCOUNT, args)
            path = Path(args[args.index("--delete") + 1].removeprefix("file://"))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(path.read_text())["Objects"], [{"Key": "image"}])
            return {}
        with patch.object(stack, "aws", side_effect=aws):
            stack.delete_objects(sorted(stack.BUCKETS)[0], [{"Key": "image"}])

    def test_unrelated_buckets_and_repositories_cannot_be_emptied(self):
        with patch.object(stack, "aws") as aws:
            with self.assertRaises(stack.Failure):
                stack.empty_bucket("production-images")
            with self.assertRaises(stack.Failure):
                stack.empty_repo("ecommerce/prod/backend")
        aws.assert_not_called()

    def test_completed_stage_is_not_repeated_and_failed_stage_is_not_recorded(self):
        record = {"done": ["already"]}
        with patch.object(stack, "save") as save, contextlib.redirect_stdout(io.StringIO()):
            with patch.object(stack, "apply_plan") as action:
                stack.stage(record, "already", action)
                action.assert_not_called()
            def fail():
                raise stack.Failure("test failure")
            with self.assertRaises(stack.Failure):
                stack.stage(record, "failed", fail)
        self.assertNotIn("failed", record["done"])
        self.assertEqual(record["progress"]["status"], "failed")
        self.assertEqual(save.call_count, 2)  # Running/failed checkpoints, never completed.

    def test_success_records_elapsed_time_only_after_action_returns(self):
        record = {"done": []}
        def action():
            self.assertNotIn("web", record["done"])
            self.assertEqual(record["progress"]["status"], "running")
        with patch.object(stack, "DISPLAY", None), patch.object(stack, "save"), \
                patch.object(stack.time, "monotonic", side_effect=[100, 108]), \
                contextlib.redirect_stdout(io.StringIO()):
            stack.stage(record, "web", action)
        self.assertEqual(record["done"], ["web"])
        self.assertEqual(record["stage_results"]["web"]["seconds"], 8)
        self.assertIsNone(record["progress"]["active"])

    def test_progress_counts_only_completed_steps_not_active_or_unknown_steps(self):
        record = {"done": ["terraform", "unrelated-old-key"],
                  "progress": {"active": "cluster", "status": "running"}}
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            progress = stack.Progress("up")
            progress.configure(record)
            progress.summary(record)
        self.assertIn("1/" + str(len(stack.UP_STAGES)), output.getvalue())
        self.assertIn("[OK] " + stack.stage_label("terraform"), output.getvalue())
        self.assertNotIn("[OK] " + stack.stage_label("cluster"), output.getvalue())

    def test_command_labels_never_include_secret_arguments(self):
        label = stack.command_label(["aws", "ssm", "put-parameter", "--value", "private-password"])
        self.assertEqual(label, "AWS ssm put-parameter")
        self.assertNotIn("private-password", label)

    def test_status_reads_checkpoint_without_aws_terraform_or_docker(self):
        record = {"mode": "building", "done": ["web"], "progress": {"active": "csi", "status": "failed"}}
        output = io.StringIO()
        with patch("sys.argv", ["dev-stack.py", "status"]), \
                patch.object(stack, "DISPLAY", None), \
                patch.object(stack, "load_record", return_value=record), \
                patch.object(stack, "aws") as aws, patch.object(stack, "run") as run, \
                contextlib.redirect_stdout(output):
            self.assertEqual(stack.main(), 0)
        aws.assert_not_called()
        run.assert_not_called()
        self.assertIn("[OK] " + stack.stage_label("web"), output.getvalue())
        self.assertIn("[lỗi] " + stack.stage_label("csi"), output.getvalue())
        self.assertNotIn("[OK] " + stack.stage_label("csi"), output.getvalue())


if __name__ == "__main__":
    unittest.main()
