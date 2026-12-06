"""The synthetic inputs here are never release assets."""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

import test_quality_screen_model_change as fixture

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import capture_rtx5090_spec_cost as capture
from compose_route_acceptance import check_live
from release_profiles import LANE_TEMPLATE, apply_lane_template, lane_runtime
import runtime_spec_cost as runtime
import spec_cost_pins as pins
import verify_release as verify

ROOT = Path(__file__).resolve().parents[1]
KEY = "1" * 64


def json_bytes(obj):
    return (json.dumps(obj) + "\n").encode()


RAW = json_bytes({"weights": [0, 0.125] * 8, "key": KEY, "format": pins.FORMAT})


class ReleasePinTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.plan = fixture.plan()
        release = self.plan["predecessor_release"]
        source = ROOT / "releases" / release
        previous = self.root / "releases" / release
        previous.mkdir(parents=True)
        shutil.copyfile(source / "manifest.json", previous / "manifest.json")
        self.previous = fixture.gate.load(previous / "manifest.json")
        profile_name = Path(self.previous["product"]["profile"]).name
        (previous / "profiles").mkdir()
        old_profile = previous / "profiles" / profile_name
        shutil.copyfile(source / "profiles" / profile_name, old_profile)
        self.plan["subjects"]["incumbent"]["profile_sha256"] = pins.sha256(old_profile.read_bytes())
        lane_raw = (ROOT / "profiles/rtx5090/qwen4.json").read_bytes()
        lane = json.loads(lane_raw)
        release = self.plan["release"]
        self.directory = self.root / "releases" / release
        (self.directory / "profiles").mkdir(parents=True)
        (self.directory / pins.PIN_DIRECTORY).mkdir()
        self.table = self.directory / pins.TABLE_ASSET
        self.table.write_bytes(RAW)
        (self.directory / LANE_TEMPLATE).write_bytes(lane_raw)
        self.manifest = {"release": release, "product": {"profile": self.previous["product"]["profile"]},
                         "components": {"ninfer": {"release_tag": "v1.0.0-qwen4-5090-beta.1",
                                                   "oci_reference": pins.REFERENCE + "sha256:" + "2"*64,
                                                   "oci_manifest_digest": "sha256:" + "2"*64,
                                                   "source_commit": "3"*40, "upstream_commit": "4"*40,
                                                   "server_binary_sha256": "5"*64}, "model": lane["model"]},
                         "runtime_identity": {"deployment_profile": f"qwen4-5090-{release}", **lane_runtime(lane)}}
        self.capture_receipt = self.directory / pins.CAPTURE_ASSET
        self.hardware = self.plan["hardware_id_sha256"]
        receipt = pins.capture_identity(self.manifest, pins.sha256(lane_raw), self.hardware)
        receipt.update(format=pins.FORMAT, key=KEY, table_sha256=pins.sha256(RAW))
        capture_raw = json_bytes(receipt)
        self.capture_receipt.write_bytes(capture_raw)
        self.manifest["spec_cost_table"] = pins.pin_binding(self.manifest, lane_raw, RAW, capture_raw)
        profile = fixture.gate.load(old_profile)
        apply_lane_template(profile, lane, self.manifest["runtime_identity"]["deployment_profile"])
        profile["server"]["spec_cost_table"] = self.manifest["spec_cost_table"]["table"]
        profile_path = self.directory / "profiles" / profile_name
        profile_path.write_bytes(json_bytes(profile))
        config = verify.configuration_identity(profile)
        self.manifest["runtime_identity"]["configuration_sha256"] = config
        (self.directory / "manifest.json").write_bytes(json_bytes(self.manifest))
        engine = self.manifest["components"]["ninfer"]
        self.plan["tools_sha256"] = fixture.gate.tools(pinned=True)
        self.plan["subjects"]["candidate"] = {
            "model_id": lane["public_model_id"], "source_commit": engine["source_commit"],
            "model_artifact_sha256": lane["model"]["artifact_sha256"], "binary_sha256": engine["server_binary_sha256"],
            "image_reference": engine["oci_reference"], "config_sha256": config,
            "profile_sha256": pins.sha256(profile_path.read_bytes()), **pins.subject_pin(self.manifest["spec_cost_table"])}

    def test_pin_bytes_are_bounded_and_shape_validated(self):
        self.assertEqual(pins.release_pin(self.root, self.manifest).source.raw, RAW)
        table = json.loads(RAW)
        for bad in (b" " * 8192, b"{}", json_bytes({**table, "format": "ninfer.speculative-cost.v3"}),
                    json_bytes({**table, "key": "X" * 64}), json_bytes({**table, "weights": [1] * 15}),
                    *(json_bytes({**table, "weights": [weight] + [0] * 15})
                      for weight in (True, -0.1, float("nan"), float("inf"), "1", 10**310)),
                    RAW.replace(b'"weights":', b'"key":"bad","weights":')):
            with self.subTest(size=len(bad)), self.assertRaises(ValueError):
                pins.table_key(bad)

    def test_missing_and_drift_are_only_local_production_outcomes(self):
        for data, expected in ((None, "table_unavailable"), (RAW + b" ", "digest_mismatch"),
                               (b"x" * 8192, "invalid_table")):
            with self.subTest(reason=expected):
                if data is None:
                    self.table.unlink()
                else:
                    self.table.write_bytes(data)
                with self.assertRaisesRegex(ValueError, expected):
                    pins.release_pin(self.root, self.manifest)
                allowed = pins.release_pin(self.root, self.manifest, production_install=True)
                self.assertEqual((allowed.digest, allowed.source.refusal), (pins.sha256(RAW), expected))
        self.capture_receipt.write_bytes(self.capture_receipt.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "capture or base template SHA-256"):
            pins.release_pin(self.root, self.manifest, production_install=True)

    def test_foreign_and_extra_pins_do_not_resolve(self):
        changed = deepcopy(self.manifest)
        changed["spec_cost_table"]["table"]["path"] = "releases/v0.20.0/" + pins.TABLE_ASSET
        with self.assertRaisesRegex(ValueError, "exact release-local path"):
            pins.release_pin(self.root, changed)
        changed.pop("spec_cost_table")
        with self.assertRaisesRegex(ValueError, "unrequested"):
            pins.release_pin(self.root, changed)
        (self.table.parent / "extra.table").touch()
        with self.assertRaisesRegex(ValueError, "only its dedicated"):
            pins.release_pin(self.root, self.manifest)

    def test_frozen_plan_checks_pin_and_independent_custody(self):
        fixture.gate.validate_plan(self.plan, self.root)
        subject = self.plan["subjects"]["candidate"]
        for key in pins.PIN_FIELDS:
            with self.subTest(field=key), patch.dict(subject, {key: "0"*64}):
                with self.assertRaisesRegex(ValueError, "plan pin differs"):
                    fixture.gate.validate_plan(self.plan, self.root)
        self.plan["hardware_id_sha256"] = "a"*64
        with self.assertRaisesRegex(ValueError, "frozen hardware custody"):
            fixture.gate.validate_plan(self.plan, self.root)

    def test_measured_arms_and_candidate_seal_reject_another_pin_or_policy(self):
        gate = fixture.gate
        captures = self.root / "captures"
        locations = {job: fixture.run_directory(captures, self.plan, i, job, arm, kind)
                     for i, (job, arm, kind) in enumerate(gate.JOBS)}
        arm = Path(locations["B1"])
        for path in (arm / "evidence/server.json", arm / "harnesses/capture-screen/receipt.json"):
            original = path.read_bytes()
            document = json.loads(original)
            outcome = document.pop("spec_cost_table")
            for invalid in ({}, {"spec_cost_table": {**outcome, "loaded_sha256": "a"*64}},
                            {"spec_cost_table": {**outcome, "on_refusal": "adaptive"}},
                            {"spec_cost_table": {**outcome, "state": "degraded", "loaded_sha256": None}}):
                with self.subTest(path=path.name, outcome=invalid):
                    path.write_bytes(json_bytes({**document, **invalid}))
                    with self.assertRaisesRegex(ValueError, "strictly loaded"):
                        gate.capture(self.plan, "B", "roles", arm)
            path.write_bytes(original)
        plan_raw = json_bytes(self.plan)
        plan_sha = pins.sha256(plan_raw)
        custody = self.root / "custody.json"
        custody.write_bytes(json_bytes({"schema_version": 1, "plan_sha256": plan_sha, "captures": {
            job: {"hardware_id_sha256": self.hardware, "receipt_sha256": pins.sha256(
                (Path(path) / "harnesses/capture-screen/receipt.json").read_bytes()), "server_sha256": pins.sha256(
                (Path(path) / "evidence/server.json").read_bytes())} for job, path in locations.items()},
        }))
        args = (self.plan, plan_sha, locations, custody)
        with patch.dict(gate.quality.PREREGISTRATION, bootstrap_resamples=11):
            card = gate.finite_json(gate.compare(*args, fixture.QualificationTests.review(gate.compare(*args))))
        product_plan = {"release": self.plan["release"], "predecessor": self.plan["predecessor_release"],
                        "decisions": [{"id": verify.MODEL_CHANGE_PLAN_ID, "kind": "scope", "sha256": plan_sha}]}
        proof = {"plan": plan_raw, "custody": custody.read_bytes(), "card": json_bytes(card)}
        verify.check_model_change(self.root, self.manifest, self.previous, product_plan, proof)
        for area in (card["candidate_seal"], card["captures"]["B2"]):
            with patch.dict(area["spec_cost_table"], loaded_sha256="b"*64):
                with self.assertRaisesRegex(ValueError, "strictly loaded"):
                    verify.check_model_change(self.root, self.manifest, self.previous, product_plan,
                                              {**proof, "card": json_bytes(card)})
        self.table.write_bytes(RAW + b"\n")
        with self.assertRaisesRegex(ValueError, "digest_mismatch"):
            verify.check_model_change(self.root, self.manifest, self.previous, product_plan, proof)

    def test_pin_only_change_gates_even_with_same_model_and_131k_context(self):
        previous = deepcopy(self.manifest)
        previous.pop("spec_cost_table")
        self.assertFalse(verify.requires_model_change(previous, deepcopy(previous)))
        self.assertTrue(verify.requires_model_change(self.manifest, previous))
        self.assertTrue(verify.requires_model_change(previous, self.manifest))

    def test_qualification_and_acceptance_never_accept_degraded(self):
        digest = pins.sha256(RAW)
        loaded = pins.strict_outcome(digest)
        degraded = {**loaded, "state": "degraded", "on_refusal": "adaptive", "loaded_sha256": None,
                    "costs_pinned": False, "refusal_reason": "profile_mismatch", "calibrated": True}
        self.assertEqual(pins.observe(degraded, digest, "adaptive")["state"], "degraded")
        with self.assertRaisesRegex(ValueError, "error startup"):
            pins.observe(degraded, digest)
        identity = self.manifest["runtime_identity"]
        engine = self.manifest["components"]["ninfer"]
        profile = {"id": "windows-docker-local", "runtime": {
            "server_binary_sha256": engine["server_binary_sha256"],
            "configuration_sha256": identity["configuration_sha256"],
            "model_sha256": self.manifest["components"]["model"]["artifact_sha256"]}}
        with self.assertRaisesRegex(SystemExit, "strictly loaded"):
            check_live(profile, {"spec_cost_table": degraded}, self.manifest)
        receipt = {"status": "passed", "hardware_id_sha256": self.hardware, "spec_cost_table": loaded,
                   "identity": {"deployment_profile": identity["deployment_profile"],
                                "config_sha256": identity["configuration_sha256"],
                                "binary_sha256": engine["server_binary_sha256"],
                                "upstream_base_sha": engine["upstream_commit"], "patch_stack_sha": engine["source_commit"],
                                "model_id": identity["public_model_id"],
                                "model_artifact_sha256": self.manifest["components"]["model"]["artifact_sha256"]},
                   "gates": {"agent_protocol": {"status": "passed", "no_resurrection": True, "spec_cost_table": loaded}}}
        errors = []
        verify.validate_rtx5090_receipt_identity(self.manifest, receipt, errors)
        self.assertEqual(errors, [])
        receipt["gates"]["agent_protocol"]["spec_cost_table"] = degraded
        verify.validate_rtx5090_receipt_identity(self.manifest, receipt, errors)
        self.assertTrue(any("restart: spec cost table must be strictly loaded" in line for line in errors))

    def test_production_serves_when_table_is_unavailable_and_calibration_has_no_fit(self):
        digest = pins.sha256(RAW)
        outcome = {"state": "degraded", "on_refusal": "adaptive", "expected_sha256": digest,
                   "loaded_sha256": None, "refusal_reason": "table_unavailable", "costs_pinned": False}
        # ninfer v2 status: a refused import may run ordinary adaptive calibration without a fit.
        status = {**outcome, "backend": "dflash2", "length_policy": "adaptive", "draft_window": 7,
                  "calibrated": False, "calibration_anchors": 0, "calibration_contexts": 0,
                  "calibration_seconds": 0.0, "target_widths": [1, 4, 8]}
        for calibrated in (False, True):
            with self.subTest(calibrated=calibrated):
                self.assertEqual(pins.observe({**status, "calibrated": calibrated}, digest, "adaptive"), outcome)
        with self.assertRaisesRegex(ValueError, "error startup"):
            pins.observe({**status, "on_refusal": "error"}, digest)
        with self.assertRaisesRegex(ValueError, "adaptive startup"):
            pins.observe({**status, "refusal_reason": "internal_error"}, digest, "adaptive")

    def test_production_degradation_requires_a_boolean_calibration_result(self):
        digest = pins.sha256(RAW)
        outcome = {"state": "degraded", "on_refusal": "adaptive", "expected_sha256": digest,
                   "loaded_sha256": None, "refusal_reason": "table_unavailable", "costs_pinned": False}
        for calibration in ({}, *({"calibrated": value} for value in (None, 0, 1, "false", []))):
            with self.subTest(calibration=calibration), self.assertRaisesRegex(ValueError, "adaptive startup"):
                pins.observe({**outcome, **calibration}, digest, "adaptive")

    @unittest.skipUnless(hasattr(os, "geteuid"), "runtime host staging uses POSIX ownership")
    def test_dedicated_bind_never_substitutes_cached_bytes_for_missing_pin(self):
        digest = pins.sha256(RAW)
        base = self.root / "binds"
        source = runtime.stage_table(pins.release_pin(self.root, self.manifest), base, [], "error")
        self.assertEqual((source / pins.TABLE_NAME).read_bytes(), RAW)
        self.table.unlink()
        pin = pins.release_pin(self.root, self.manifest, production_install=True)
        self.assertEqual(runtime.stage_table(pin, base, [], "adaptive"), source)
        self.assertEqual(list(source.iterdir()), [])
        # Entrypoint from the CUDA 13.1 runtime's docker image inspect Config; a
        # container inherits it while the launcher replaces the image's default Cmd.
        config = {"Entrypoint": ["/opt/nvidia/nvidia_entrypoint.sh"],
                  "Cmd": ["/usr/local/bin/ninfer-serve", "/models/model.ninfer",
                          *runtime.pin_arguments(digest, "adaptive")]}
        inspected = {"Mounts": [{"Destination": pins.MOUNT_TARGET, "Source": str(source),
                                 "Type": "bind", "RW": False}],
                     "Config": config}
        runtime.verify_mount(inspected, source, digest, "adaptive")
        for unexpected in (None, [], ["/bin/sh"], ["/opt/nvidia/nvidia_entrypoint.sh", "/bin/sh"]):
            with self.subTest(entrypoint=unexpected), patch.dict(config, Entrypoint=unexpected):
                with self.assertRaisesRegex(ValueError, "entrypoint differs"):
                    runtime.verify_mount(inspected, source, digest, "adaptive")
        with patch.dict(config, Cmd=["/bin/sh", *config["Cmd"][1:]]):
            with self.assertRaisesRegex(ValueError, "server command"):
                runtime.verify_mount(inspected, source, digest, "adaptive")
        inspected["Mounts"][0]["RW"] = True
        with self.assertRaisesRegex(ValueError, "read-only"):
            runtime.verify_mount(inspected, source, digest, "adaptive")


@unittest.skipUnless(hasattr(os, "geteuid"), "runtime capture uses POSIX ownership")
class CaptureTests(unittest.TestCase):
    def capture_inputs(self, root):
        model = root / "model"
        model.write_bytes(b"model fixture")
        lane = fixture.gate.load(ROOT / "profiles/rtx5090/qwen4.json")
        lane["model"].update(artifact_bytes=model.stat().st_size, artifact_sha256=pins.sha256(model.read_bytes()))
        template = root / LANE_TEMPLATE
        template.write_bytes(json_bytes(lane))
        gpu = "NVIDIA GeForce RTX 5090, GPU-00000000-1b11-2c22-3d33-440000000000"
        args = argparse.Namespace(release="v1.0.0", image=pins.REFERENCE + "sha256:" + "a"*64,
                                  source_commit="b"*40, binary_sha256="c"*64, hardware_id_sha256=capture.hardware_digest(gpu),
                                  model=model, lane_template=template, out=root / "new",
                                  seccomp=ROOT / "examples/manual-tunnel/ninfer_io_uring_seccomp.json", timeout=5)
        return args, lane, gpu

    def test_capture_uses_release_constraints_and_disposes_private_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            args, lane, gpu = self.capture_inputs(root)
            commands = []
            config = {"Entrypoint": ["/opt/nvidia/nvidia_entrypoint.sh"]}

            def engine(*argv, **_):
                commands.append(argv)
                if argv[0] == "create":
                    self.assertNotIn("--entrypoint", argv)
                    config["Cmd"] = argv[argv.index(args.image) + 1:]
                    self.assertEqual(config["Cmd"][:2], ("/usr/local/bin/ninfer-serve", "/models/model.ninfer"))
                    self.assertEqual(argv[argv.index("--publish") + 1], "127.0.0.1:29999:8080")
                    self.assertEqual(argv[argv.index("--memory") + 1], f"{lane['container_memory_mib']}m")
                    self.assertEqual(argv[argv.index("--memory-swap") + 1], argv[argv.index("--memory") + 1])
                    self.assertIn("type=bind,source=" + str(args.model) + ",target=/models/model.ninfer,readonly", argv)
                    self.assertTrue(set(lane["arguments"]) <= set(argv), "must keep durable tuning unchanged")
                    self.assertNotIn("--spec-cost-table", argv)
                    export = next(arg for arg in argv if arg.endswith(",target=/capture"))
                    output = Path(export.removeprefix("type=bind,source=").removesuffix(",target=/capture"))
                    self.assertFalse((output / pins.TABLE_NAME).exists())
                    (output / pins.TABLE_NAME).write_bytes(RAW)
                    return "disposable-id"
                if argv[:2] == ("container", "inspect"):
                    return json.dumps(config)
                if "sha256sum" in argv:
                    return args.binary_sha256 + "  /usr/local/bin/ninfer-serve"
                if "nvidia-smi" in argv:
                    return gpu
                if argv[0] == "port":
                    return "127.0.0.1:29999"
                return ""

            served = {"artifact_type": "ninfer_server_status", "status": "ok", "schema_version": 2,
                      "identity": {"patch_stack_sha": args.source_commit, "binary_sha256": args.binary_sha256,
                                   "model_artifact_sha256": lane["model"]["artifact_sha256"], "build_profile": "rtx5090",
                                   "deployment_profile": f"qwen4-5090-{args.release}", "source_dirty": False},
                      "runtime": {"public_model_id": lane["public_model_id"], "max_context": 131072,
                                  "speculative_backend": "dflash2"},
                      "scheduler": {"max_concurrency": lane_runtime(lane)["maximum_concurrency"]},
                      "speculative": {"state": "captured", "costs_pinned": True, "calibrated": True,
                                      "on_refusal": "error", "expected_sha256": None, "loaded_sha256": None,
                                      "refusal_reason": None}}
            with (patch.object(capture, "docker", side_effect=engine),
                  patch.object(capture, "status_at", return_value=served),
                  patch.object(capture, "private_port", return_value=29999)):
                receipt = capture.capture(args)
                self.assertEqual(commands[-1], ("rm", "--force", "disposable-id"))
                self.assertEqual({p.name for p in args.out.iterdir()}, {pins.TABLE_NAME, "capture.json"})
                self.assertEqual(receipt["table_sha256"], pins.sha256(RAW))
                self.assertEqual(receipt["lane_template_sha256"], pins.sha256(args.lane_template.read_bytes()))
                self.assertEqual(receipt["hardware_id_sha256"], args.hardware_id_sha256)
                with self.assertRaises(FileExistsError):
                    capture.capture(args)
                self.assertEqual(commands[-1], ("rm", "--force", "disposable-id"))

    def test_capture_refuses_altered_launch_config_before_start(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            args, _, gpu = self.capture_inputs(root)
            entrypoint = ["/opt/nvidia/nvidia_entrypoint.sh"]
            serve = ["/usr/local/bin/ninfer-serve", "/models/model.ninfer"]
            for index, (config, message) in enumerate((
                ({"Cmd": serve}, "entrypoint differs"),
                ({"Entrypoint": None, "Cmd": serve}, "entrypoint differs"),
                ({"Entrypoint": [], "Cmd": serve}, "entrypoint differs"),
                ({"Entrypoint": ["/bin/sh"], "Cmd": serve}, "entrypoint differs"),
                ({"Entrypoint": [*entrypoint, "/bin/sh"], "Cmd": serve}, "entrypoint differs"),
                ({"Entrypoint": entrypoint, "Cmd": ["/bin/sh"]}, "server command"),
            )):
                args.out = root / f"refused-{index}"
                commands = []

                def engine(*argv, **_):
                    commands.append(argv)
                    if "sha256sum" in argv:
                        return args.binary_sha256
                    if "nvidia-smi" in argv:
                        return gpu
                    if argv[0] == "create":
                        return "disposable-id"
                    if argv[:2] == ("container", "inspect"):
                        return json.dumps(config)
                    if argv[0] == "start":
                        self.fail("capture started before checking the inherited entrypoint and serve command")
                    return ""

                with (self.subTest(config=config), patch.object(capture, "docker", side_effect=engine),
                      patch.object(capture, "private_port", return_value=29999)):
                    with self.assertRaisesRegex(ValueError, message):
                        capture.capture(args)
                    self.assertEqual(commands[-1], ("rm", "--force", "disposable-id"))
                    self.assertEqual(list(args.out.iterdir()), [])
