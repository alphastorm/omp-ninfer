"""Long-context admission and evidence must follow the selected candidate, not 128K defaults."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import tempfile
import tomllib
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from client_acceptance import container_configuration
from make_qwen4_context_fixture import build_fixture
from qualify_rtx5090_profile import EXPECTED_LONG, gate_long_context
from release_profiles import apply_lane_template, client_admission_config, context_budget, models_fragment
from verify_release import configuration_identity, lane_template_errors


def load(name):
    return json.loads((ROOT / "profiles/rtx5090" / (name + ".json")).read_text())


def option(lane, flag, value):
    lane["arguments"][lane["arguments"].index(flag) + 1] = value


class ContextCapacityTests(unittest.TestCase):
    def test_concrete_candidates_project_context_and_fit_declared_pool_counts(self):
        for name, window, concurrency in (("qwen4-256k-fp8-c2", 262144, 2),
                                           ("qwen4-512k-fp8-c1", 524288, 1),
                                           ("qwen4-1m-nvfp4-c1", 1048576, 1)):
            with self.subTest(name=name):
                lane = load(name)
                self.assertEqual(lane_template_errors(lane), [])
                budget = context_budget(lane)
                self.assertEqual((budget["maximum_context_tokens"], budget["full_context_requests"]),
                                 (window, concurrency))
                self.assertLessEqual(budget["device_required_bytes"], budget["device_context_bytes"])
                self.assertLessEqual(budget["host_required_bytes"], budget["host_context_bytes"])
                for path in ROOT.glob("profiles/qwen38-rtx5090-*.json"):
                    profile = json.loads(path.read_text())
                    apply_lane_template(profile, lane, "qwen4-context-test")
                    self.assertIn(f"contextWindow: {window}\n", models_fragment(profile, lane))
                admission = client_admission_config((ROOT / "examples/manual-tunnel/fail-closed.yml").read_text(), lane)
                self.assertIn(f"    ninfer-beta: {concurrency}\n", admission)
                self.assertIn(f"    ninfer-main: {concurrency}\n", admission)
                self.assertIn("    ninfer-native-3090: 2\n", admission)
                self.assertIn("    ninfer-native-4090: 1\n", admission)

    def test_insufficient_shared_pools_and_native_domain_are_refused(self):
        cases = []
        lane = load("qwen4-1m-nvfp4-c1")
        option(lane, "--kv-dtype", "fp8")
        cases.append((lane, "shared Device context"))
        lane = load("qwen4-512k-fp8-c1")
        option(lane, "--max-concurrency", "2")
        lane["context_policy"] = {"full_context_requests": 2, "retained_full_contexts": 2}
        cases.append((lane, "shared Device context"))
        lane = load("qwen4-512k-fp8-c1")
        option(lane, "--host-cache-capacity", "4GiB")
        cases.append((lane, "Host context pool"))
        lane = load("qwen4-512k-fp8-c1")
        lane["container_memory_mib"] = 28672
        cases.append((lane, "non-cache envelope"))
        lane = load("qwen4-1m-nvfp4-c1")
        option(lane, "--max-context", "1048577")
        cases.append((lane, "1,048,576-token domain"))
        for lane, message in cases:
            with self.subTest(message=message):
                self.assertTrue(any(message in error for error in lane_template_errors(lane)))

    def test_new_candidates_bind_schema35_without_relabelling_the_original_template(self):
        original = load("qwen4")
        self.assertEqual(original["request_log_schema_version"], 34)
        self.assertEqual(lane_template_errors(original), [])
        original["request_log_schema_version"] = 35
        self.assertTrue(any("schema 34" in error for error in lane_template_errors(original)))
        for name in ("qwen4-256k-fp8-c2", "qwen4-512k-fp8-c1", "qwen4-1m-nvfp4-c1"):
            lane = load(name)
            self.assertEqual(lane["request_log_schema_version"], 35)
            self.assertEqual(lane_template_errors(lane), [])
            for schema in (34, 35.0, 36):
                with self.subTest(name=name, schema=schema):
                    lane["request_log_schema_version"] = schema
                    self.assertTrue(any("schema 35" in error for error in lane_template_errors(lane)))
        lane = load("qwen4-512k-fp8-c1")
        option(lane, "--max-context", "500000")
        self.assertTrue(any("only for the three" in error for error in lane_template_errors(lane)))

    def test_context_policy_must_cover_the_scheduler_and_keep_the_template_closed(self):
        lane = load("qwen4-256k-fp8-c2")
        for policy, message in (
            (None, "requires full-context and retained-session counts"),
            ({"full_context_requests": 2}, "requires full-context and retained-session counts"),
            ({**lane["context_policy"], "other": 1}, "requires full-context and retained-session counts"),
            ({"full_context_requests": 1, "retained_full_contexts": 2}, "must equal scheduler concurrency"),
            ({"full_context_requests": 2, "retained_full_contexts": 1}, "must equal scheduler concurrency"),
            ({"full_context_requests": 2, "retained_full_contexts": True}, "must equal scheduler concurrency"),
        ):
            with self.subTest(policy=policy):
                self.assertTrue(any(message in error for error in lane_template_errors({**lane, "context_policy": policy})))
        self.assertTrue(any("unsupported fields" in error for error in lane_template_errors({**lane, "unknown": 1})))
        self.assertTrue(any("requires full-context and retained-session counts" in error for error in
                            lane_template_errors({key: value for key, value in lane.items() if key != "context_policy"})))

    def test_truncated_or_missing_long_context_values_return_validation_errors(self):
        for flag in ("--context-capacity", "--host-cache-capacity", "--kv-dtype"):
            lane = load("qwen4-512k-fp8-c1")
            index = lane["arguments"].index(flag)
            del lane["arguments"][index:index + 2]
            self.assertTrue(lane_template_errors(lane))
            lane["arguments"].append(flag)
            self.assertTrue(lane_template_errors(lane))
            with self.assertRaisesRegex(ValueError, "requires a value"):
                context_budget(lane)

    def test_live_client_reads_bound_container_profiles_and_refuses_changed_launch(self):
        lane = load("qwen4-512k-fp8-c1")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = root / "releases/v1.0.0/profiles"
            directory.mkdir(parents=True)
            for path in ROOT.glob("profiles/qwen38-rtx5090-*.json"):
                profile = json.loads(path.read_text())
                apply_lane_template(profile, lane, "qwen4-context-test")
                profile["release"] = "v1.0.0"
                (directory / path.name).write_text(json.dumps(profile))
            manifest = {"runtime_identity": {"configuration_sha256": configuration_identity(profile)}}
            (directory.parent / "manifest.json").write_text(json.dumps(manifest))
            for route in ("rtx5090-macos-client", "rtx5090-windows-client"):
                self.assertEqual(container_configuration(root, "v1.0.0", route),
                                 {"max_context": 524288, "concurrency": 1, "public_model_id": "q4-ninfer"})
            path = next(directory.glob("*manual-tunnel.json"))
            profile = json.loads(path.read_text())
            profile["server"]["arguments"] += ["--unbound-option"]
            path.write_text(json.dumps(profile))
            with self.assertRaisesRegex(ValueError, "manifest configuration identity"):
                container_configuration(root, "v1.0.0", "rtx5090-macos-client")

    def test_standalone_server_and_client_capacities_match(self):
        directory = ROOT / "examples/qwen4-long-context"
        pro = tomllib.loads((directory / "pro6000-1m-fp8-c4.toml").read_text())
        self.assertEqual(pro["engine"]["max_context"], 1048576)
        self.assertEqual(pro["engine"]["max_concurrency"], 4)
        self.assertEqual(pro["engine"]["pending_timeout"], "180s")
        self.assertEqual(pro["server"]["host"], "127.0.0.1")
        self.assertNotIn("allow_unauthenticated", pro["server"])
        lane = load("qwen4-1m-nvfp4-c1")
        for flag, value in (("--kv-dtype", "fp8"), ("--max-concurrency", "4"),
                            ("--context-capacity", pro["engine"]["context_capacity"]),
                            ("--host-cache-capacity", pro["context_cache"]["host_capacity"])):
            option(lane, flag, value)
        lane["container_memory_mib"] = 73728
        lane["context_policy"] = {"full_context_requests": 4, "retained_full_contexts": 4}
        self.assertLess(context_budget(lane)["device_required_bytes"], 48 * 1024**3)
        self.assertIn("contextWindow: 1048576", (directory / "pro6000-models.fragment.yml").read_text())
        self.assertIn("ninfer-qwen4-pro6000-experiment: 4", (directory / "pro6000-config.yml").read_text())


class CountedContextTests(unittest.TestCase):
    def fixture_path(self, value):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name) / "fixture.json"
        path.write_text(json.dumps(value))
        return path

    def test_correct_128k_answer_does_not_pass_a_512k_gate(self):
        document = {"choices": [{"message": {"content": EXPECTED_LONG}}],
                    "usage": {"prompt_tokens": 131072, "completion_tokens": 12}}
        lane = SimpleNamespace(model="q4-ninfer", _request=lambda *a, **k: document)
        result = gate_long_context(lane, self.fixture_path([]), None,
                                   minimum_prompt_tokens=520000, maximum_context_tokens=524288)
        self.assertTrue(result["exact_output"])
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["context_size_passed"])

    def test_builder_counts_the_actual_request_and_generation_must_match(self):
        requests = []
        def count(path, request, timeout):
            self.assertEqual(path, "/v1/responses/input_tokens")
            self.assertEqual(request["reasoning"], {"effort": "none"})
            requests.append(copy.deepcopy(request))
            return {"input_tokens": len(request["input"].split())}
        fixture = build_fixture(SimpleNamespace(model="q4-ninfer", _request=count), 262144, 4096, 1, .15)
        self.assertGreaterEqual(fixture["counted_prompt_tokens"], 262144 - 4096 - 256)
        self.assertLessEqual(fixture["counted_prompt_tokens"], 262144 - 4096)
        self.assertIn(fixture["request"], requests)
        def generate(path, payload, timeout):
            self.assertEqual(path, "/v1/responses")
            for key, value in fixture["request"].items():
                self.assertEqual(payload[key], value)
            return {"output": [{"type": "message", "content": [
                        {"type": "output_text", "text": fixture["expected_output"]}]}],
                    "usage": {"input_tokens": actual[0], "output_tokens": 12}}
        lane = SimpleNamespace(model="q4-ninfer", _request=generate)
        actual = [fixture["counted_prompt_tokens"]]
        path = self.fixture_path(fixture)
        self.assertEqual(gate_long_context(lane, path, None)["status"], "passed")
        actual[0] += 1
        result = gate_long_context(lane, path, None)
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["counter_matches_generation"])
        actual[0] = fixture["counted_prompt_tokens"]
        path = self.fixture_path({**fixture, "reserved_tokens": 8192})
        result = gate_long_context(lane, path, None)
        self.assertTrue(result["counter_matches_generation"])
        self.assertFalse(result["context_size_passed"])
        with self.assertRaisesRegex(ValueError, "cannot override"):
            gate_long_context(lane, path, None, request_options={"reasoning": {"effort": "low"}})
        with self.assertRaisesRegex(ValueError, "fixture ceiling"):
            gate_long_context(lane, path, None, maximum_context_tokens=1048576)


if __name__ == "__main__":
    unittest.main()
