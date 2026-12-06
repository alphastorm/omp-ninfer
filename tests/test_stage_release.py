from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTOR = ROOT / "tests" / "fixtures" / "upstream-omp-component.json"
SOURCE = "v0.7.4"
# Legacy component lineages exercise their historical contract, not future admission.
TARGET = "v0.17.2"
# Staging mechanics start from an immutable accepted source, not an unqualified restage.
CURRENT = "v0.12.2"
ACCEPTED_PROFILES = ROOT / "tests/fixtures/profiles-v0.12.2"
sys.path.insert(0, str(ROOT / "scripts"))
from verify_release import checkpoint_host_directory, configuration_identity, product_version
from render_compatibility import render
from release_io import atomic_write, atomic_write_json
from release_profiles import LANE_TEMPLATE, apply_lane_template, lane_runtime

LONG_CONTEXT_TEMPLATES = (
    ("qwen4-256k-fp8-c2.json", 262144, "fp8", 2),
    ("qwen4-512k-fp8-c1.json", 524288, "fp8", 1),
    ("qwen4-1m-nvfp4-c1.json", 1048576, "nvfp4", 1),
)

HISTORY_SPEC = importlib.util.spec_from_file_location("staging_history", ROOT / "tests/history.py")
assert HISTORY_SPEC is not None and HISTORY_SPEC.loader is not None
HISTORY = importlib.util.module_from_spec(HISTORY_SPEC)
HISTORY_SPEC.loader.exec_module(HISTORY)


class StageReleaseTests(unittest.TestCase):
    def test_template_refuses_unqualified_ple_placement(self):
        from verify_release import lane_template_errors
        lane = self.load(ROOT / "profiles/rtx5090/qwen4.json")
        self.assertEqual(lane_template_errors(lane), [])
        index = lane["arguments"].index("--ple-placement")
        for placement in (["--ple-placement", "auto"], ["--ple-placement", "disk"], []):
            with self.subTest(placement=placement):
                args = lane["arguments"][:index] + placement + lane["arguments"][index + 2:]
                self.assertTrue(any("explicit Host PLE" in e for e in lane_template_errors({**lane, "arguments": args})))

    def test_template_refuses_unqualified_resource_budgets(self):
        from verify_release import lane_template_errors
        lane = self.load(ROOT / "profiles/rtx5090/qwen4.json")
        self.assertEqual(lane_template_errors(lane), [])
        for field, value, message in (
            ("container_memory_mib", 28 * 1024 - 1, "container_memory_mib"),
            ("minimum_runtime_memory_mib", 30 * 1024 - 1, "minimum_runtime_memory_mib"),
            ("container_memory_mib", 28 * 1024 + 1, "outside the container"),
            ("minimum_disk_gib", 79, "minimum_disk_gib"),
            ("container_swap_mib", 1, "swap"),
        ):
            with self.subTest(field=field, value=value):
                self.assertTrue(any(message in error for error in lane_template_errors({**lane, field: value})))

    def stage_qwen4(self, template="qwen4.json", *, predecessor=None, rejected_receipts=(), pin=False):
        if predecessor is None:
            source, release = "v0.20.0", "v0.21.0"
            temporary = tempfile.TemporaryDirectory()
            self.addCleanup(temporary.cleanup)
            root = Path(temporary.name) / "product"
            HISTORY.resolve_commits(source)
            subprocess.run(["git", "clone", "--quiet", "--config", "core.autocrlf=false",
                            "--shared", "--branch", source, str(ROOT), str(root)],
                           check=True, capture_output=True)
            shutil.copytree(ROOT / "scripts", root / "scripts", dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(ROOT / "profiles/rtx5090", root / "profiles/rtx5090", dirs_exist_ok=True)
            src = root / "releases" / source
        else:
            src = predecessor
            root, source, release = src.parents[1], src.name, "v0.21.1"
        lane_file = root / "profiles/rtx5090" / template
        lane = self.load(lane_file)
        profile_path = next((src / "profiles").glob("*.json"))
        profile = self.load(profile_path)
        apply_lane_template(profile, lane, f"qwen4-5090-{release}")
        config = configuration_identity(profile)
        tag = f"v1.0.0-qwen4-5090-beta.{1 if predecessor is None else 2}"
        stem = "ninfer-qwen4-rtx5090-v1.0.0-linux-x86_64-cuda13.1"
        archive = root / "runtime-source.tar.gz"
        archive.write_bytes(b"new engine source\n" if predecessor is None else b"updated engine source\n")
        source_archive_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        checksums = root / "SHA256SUMS"
        checksums.write_text(f"{'4'*64}  {stem}.tar.gz\n{'5'*64}  {stem}.spdx.json\n"
                             f"{source_archive_sha}  runtime-source-ffffffff.tar.gz\n")
        lifecycle = "e" * 64
        receipt = self.load(src / "qualification/rtx5090.json")
        receipt["identity"].update(patch_stack_sha="f"*40, upstream_base_sha="9"*40, binary_sha256="7"*64,
                                   config_sha256=config, deployment_profile=f"qwen4-5090-{release}",
                                   model_id=lane["public_model_id"], model_artifact_sha256=lane["model"]["artifact_sha256"])
        if lane["request_log_schema_version"] == 35:
            receipt["request_log_schema_version"] = 35
            receipt["gates"]["prefill_curve"]["prompt_tokens"] = lane_runtime(lane)["maximum_context_tokens"] - 4096 - 256
        receipt_path = root / "rtx5090.json"
        target = root / "releases" / release
        driver_arguments = [
            "--release", release, "--release-tag", tag, "--source-tag", tag.replace("beta", "source"),
            "--archive-name", stem + ".tar.gz", "--archive-sha", "4"*64, "--sbom-sha", "5"*64,
            "--source-commit", "f"*40, "--upstream-commit", "9"*40, "--source-archive", str(archive),
            "--runtime-receipt-release", tag, "--image-digest", "sha256:"+"6"*64, "--binary-sha", "7"*64,
            "--source-archive-sha", source_archive_sha,
            "--checksums", str(checksums), "--lane-template", str(lane_file),
            "--lifecycle-sha256", lifecycle, "--lane-receipt", str(receipt_path)]
        if pin:
            import spec_cost_pins as pins

            table_path = root / "table.fixture"
            capture_path = root / "capture.fixture"
            raw = json.dumps({"format": pins.FORMAT, "key": "1"*64, "weights": [0.125] * 16}).encode()
            table_path.write_bytes(raw)
            hardware = "2" * 64
            self.save(capture_path, {
                **pins.capture_subject(release, pins.REFERENCE + "sha256:" + "6"*64, "f"*40, "7"*64,
                                       lane["model"]["artifact_sha256"], lane["public_model_id"],
                                       pins.sha256(lane_file.read_bytes()), hardware),
                "format": pins.FORMAT, "key": "1"*64, "table_sha256": pins.sha256(raw),
            })
            render = root / "pin-preview"
            pin_args = ["--spec-cost-table", str(table_path), "--spec-cost-capture", str(capture_path)]
            result = self.stage(root, None, source_release=source, dependency_args=[
                *driver_arguments[:-2], *pin_args, "--render-pin-profiles", str(render)])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            config = json.loads(result.stdout)["configuration_sha256"]
            receipt["identity"]["config_sha256"] = config
            receipt.update(status="passed", hardware_id_sha256=hardware,
                           spec_cost_table=pins.strict_outcome(pins.sha256(raw)))
            receipt["gates"]["agent_protocol"] = {"status": "passed", "no_resurrection": True,
                                                 "spec_cost_table": receipt["spec_cost_table"]}
            driver_arguments += pin_args
        for changes, error in rejected_receipts:
            self.save(receipt_path, {**receipt, **changes})
            result = self.stage(root, None, source_release=source, config_sha=config, dependency_args=driver_arguments)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn(error, result.stderr)
            self.assertFalse(target.exists(), "an inadmissible receipt must not stage a draft")
        self.save(receipt_path, receipt)
        result = self.stage(root, None, source_release=source, config_sha=config, dependency_args=driver_arguments)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        if pin:
            preview = render / "releases" / release
            for path in (preview / "profiles").glob("*.json"):
                self.assertEqual((target / "profiles" / path.name).read_bytes(), path.read_bytes())
            for name in (pins.TABLE_ASSET, pins.CAPTURE_ASSET, LANE_TEMPLATE):
                self.assertEqual((target / name).read_bytes(), (preview / name).read_bytes())
        return root, src, target, lane, config, lifecycle

    def promote_qwen4(self, root, target):
        spec = importlib.util.spec_from_file_location("q4_rebind", root / "scripts/rebind_release.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.promote_root(target.name, target / "manifest.json")

    def release_tool(self, root, release, tool, *flags):
        return subprocess.run([sys.executable, f"scripts/{tool}.py", "--release", release, *flags],
                              cwd=root, capture_output=True, text=True)

    def test_model_family_transition_stages_both_client_routes_and_keeps_native_weights(self):
        for template, window, dtype, concurrency in (("qwen4.json", 131072, "fp8", 2), *LONG_CONTEXT_TEMPLATES):
            with self.subTest(template=template):
                self.assert_qwen4_routes(template, window, dtype, concurrency)

    def test_pinned_profiles_and_capture_are_staged_without_reencoding(self):
        import spec_cost_pins as pins

        root, _, target, _, config, _ = self.stage_qwen4(pin=True)
        manifest = self.load(target / "manifest.json")
        pin = pins.release_pin(root, manifest)
        self.assertEqual(self.load(target / "qualification.json")["spec_cost_table"], pin.binding)
        self.promote_qwen4(root, target)
        for snapshot in (target / "profiles").glob("*.json"):
            promoted = root / "profiles" / snapshot.name
            self.assertEqual(promoted.read_bytes(), snapshot.read_bytes())
            profile = self.load(promoted)
            self.assertEqual(profile["server"]["spec_cost_table"], pin.binding["table"])
            profile["server"].pop("spec_cost_table")
            self.assertNotEqual(configuration_identity(profile), config)
        snapshot = target / "profiles/qwen38-rtx5090-windows-docker-local.json"
        profile = self.load(snapshot)
        profile["server"].pop("spec_cost_table")
        self.save(snapshot, profile)
        result = self.release_tool(root, target.name, "verify_release", "--json")
        self.assertIn("both release-local route snapshots", result.stdout)

    def assert_qwen4_routes(self, template, window, dtype, concurrency):
        from client_acceptance import container_configuration

        root, src, target, lane, config, lifecycle = self.stage_qwen4(template)
        previous = self.load(src / "manifest.json")
        manifest = self.load(target / "manifest.json")
        self.assertEqual(manifest["components"]["native_model"], previous["components"]["model"])
        self.assertEqual(manifest["components"]["ninfer"]["upstream_commit"], "9"*40)
        for row, old in zip(manifest["components"]["ninfer_variants"], previous["components"]["ninfer_variants"], strict=True):
            for key in ("id", "model_artifact_sha256", "release_tag", "source_commit", "package_sha256"):
                self.assertEqual(row[key], old[key])
        self.assertEqual(manifest["runtime_identity"]["public_model_id"], "q4-ninfer")
        self.assertEqual(self.load(target / LANE_TEMPLATE), lane)
        schema = 34 if template == "qwen4.json" else 35
        for row in self.load(target / "compatibility.json")["profiles"]:
            self.assertEqual(row["runtime"]["kv_dtype"], dtype)
            self.assertEqual(row["runtime"]["request_log_schema_version"], schema)
            self.assertEqual(row["runtime"]["maximum_context_tokens"], window)
            self.assertEqual(row["runtime"]["maximum_concurrency"], concurrency)
            self.assertEqual(row["lifecycle"]["script_sha256"], lifecycle)
        for route in ("rtx5090-macos-client", "rtx5090-windows-client"):
            self.assertEqual(container_configuration(root, target.name, route),
                             {"public_model_id": "q4-ninfer", "max_context": window, "concurrency": concurrency})
        for snapshot in (target / "profiles").glob("*.json"):
            self.assertEqual(configuration_identity(self.load(snapshot)), config)
            self.assertEqual(self.load(root / "profiles" / snapshot.name)["model"]["public_id"], "q38-ninfer")
        self.promote_qwen4(root, target)
        for route in ("manual-tunnel", "windows-docker-local"):
            fragment = (root / "examples" / route / "models.fragment.yml").read_text()
            self.assertIn("- id: q4-ninfer\n", fragment)
            self.assertIn('effortMap: {"minimal": "none"}', fragment)
            self.assertNotIn("qwen3", fragment)
            self.assertIn(f"contextWindow: {window}\n", fragment)
        admission = (root / "examples/manual-tunnel/fail-closed.yml").read_text()
        self.assertIn(f"    ninfer-beta: {concurrency}\n", admission)
        self.assertIn(f"    ninfer-main: {concurrency}\n", admission)

    def test_carried_qwen4_template_survives_successor_candidate_audit(self):
        root, _, source, _, _, _ = self.stage_qwen4()
        self.promote_qwen4(root, source)
        self.mirror_predecessor(root, source)
        atomic_write(source / "NINFER_RELEASE_NOTES.md", "# Qualified predecessor fixture\n")
        manifest = self.load(source / "manifest.json")
        manifest["qualification"]["runtime_release_eligible"] = True
        self.save(source / "manifest.json", {**manifest, "status": "ready"})
        qualification = source / "qualification.json"
        self.save(qualification, {**self.load(qualification), "status": "runtime-release-eligible"})
        release = "v0.21.1"
        target = root / "releases" / release
        atomic_write(target / "NINFER_RELEASE_NOTES.md", "# Client-only successor\n")
        descriptor = ROOT / "releases/v0.21.0/qualification/client-components.json"
        result = self.stage(root, descriptor, source_release=source.name,
                            dependency_args=["--release", release, "--prepared-draft"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotEqual(self.load(target / "manifest.json")["components"]["omp"]["upstream_tag"],
                            manifest["components"]["omp"]["upstream_tag"])
        result = self.release_tool(root, release, "receipt_audit", "--phase", "lane-stage",
                                   "--prune-unbound", "--as-of", "2026-12-05")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.release_tool(root, release, "rebind_release", "--draft")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.release_tool(root, release, "verify_release", "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        audit = self.load(target / "qualification/receipt-audit.json")
        row = next(row for row in audit["files"] if row["file"] == LANE_TEMPLATE)
        self.assertEqual(row["disposition"], "kept")
        self.assertEqual((target / LANE_TEMPLATE).read_bytes(), (source / LANE_TEMPLATE).read_bytes())

    def test_model_change_cannot_enter_admission_without_a_comparison_card(self):
        from aggregate_qualification import admit, aggregate
        from release_plan import initial_plan

        root, _, target, _, _, _ = self.stage_qwen4()
        engine = self.load(target / "manifest.json")["components"]["ninfer"]
        plan = initial_plan(root, target.name, recut=[
            f"rtx5090-container={engine['release_tag']}@{engine['source_commit']}"])
        plan_path = target / "plan.json"
        self.save(plan_path, plan)
        with self.assertRaisesRegex(ValueError, "model-change.*requires"):
            admit(root, target.name, plan_path, {})
        with self.assertRaisesRegex(ValueError, "model-change.*requires"):
            aggregate(root, target.name, plan_path, {}, None)

    def test_same_model_long_context_requires_a_new_comparison_and_lane_receipt(self):
        from aggregate_qualification import admit, aggregate
        from release_plan import initial_plan

        root, _, original, _, original_config, _ = self.stage_qwen4()
        self.promote_qwen4(root, original)
        self.mirror_predecessor(root, original)
        atomic_write(original / "NINFER_RELEASE_NOTES.md", "# Qualified predecessor fixture\n")
        previous = self.load(original / "manifest.json")
        previous["qualification"]["runtime_release_eligible"] = True
        self.save(original / "manifest.json", {**previous, "status": "ready"})
        qualification = original / "qualification.json"
        self.save(qualification, {**self.load(qualification), "status": "runtime-release-eligible"})
        _, _, target, _, config, _ = self.stage_qwen4("qwen4-512k-fp8-c1.json", predecessor=original)
        manifest = self.load(target / "manifest.json")
        self.assertEqual(manifest["components"]["model"], previous["components"]["model"])
        self.assertNotEqual(original_config, config)
        self.assertIs(manifest["qualification"]["runtime_release_eligible"], False)
        engine = manifest["components"]["ninfer"]
        plan_path = target / "plan.json"
        self.save(plan_path, initial_plan(root, target.name, recut=[
            f"rtx5090-container={engine['release_tag']}@{engine['source_commit']}"]))
        with self.assertRaisesRegex(ValueError, "requires a bound comparison plan, custody and card"):
            admit(root, target.name, plan_path, {})
        with self.assertRaisesRegex(ValueError, "requires a bound comparison plan, custody and card"):
            aggregate(root, target.name, plan_path, {}, None)

        # Re-hashing the receipt into compatibility is not proof of another launch identity.
        shutil.copyfile(original / "qualification/rtx5090.json", target / "qualification/rtx5090.json")
        rebound = self.release_tool(root, target.name, "rebind_release", "--draft")
        self.assertEqual(rebound.returncode, 0, rebound.stdout + rebound.stderr)
        result = self.release_tool(root, target.name, "verify_release", "--json")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertTrue(any("qualification receipt identity.config_sha256" in error
                            for error in json.loads(result.stdout)["errors"]), result.stdout)

    def test_long_context_admission_refuses_legacy_measurements_and_unobserved_schema(self):
        from aggregate_qualification import verify_runtime
        from qualification_bundle import Inputs

        for template, window, _, _ in LONG_CONTEXT_TEMPLATES:
            with self.subTest(template=template):
                def measured(prompt):
                    return {"gates": {"prefill_curve": {"status": "passed", "prompt_tokens": prompt}}}

                rejections = (
                    (measured(130048), "measured prompt tokens"),
                    (measured(window - 4096 + 1), "measured prompt tokens"),
                    ({"request_log_schema_version": 34}, "observe request log schema 35"),
                    ({"request_log_schema_version": None}, "observe request log schema 35"),
                )
                root, source, target, _, _, _ = self.stage_qwen4(template, rejected_receipts=rejections)
                receipt_path = target / "qualification/rtx5090.json"
                receipt = self.load(receipt_path)
                manifest = self.load(target / "manifest.json")
                previous = self.load(source / "manifest.json")
                for changes, error in (rejections[0], rejections[2]):
                    self.save(receipt_path, {**receipt, **changes})
                    rebound = self.release_tool(root, target.name, "rebind_release", "--draft")
                    self.assertEqual(rebound.returncode, 0, rebound.stdout + rebound.stderr)
                    result = self.release_tool(root, target.name, "verify_release", "--json")
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertTrue(any(error in message for message in json.loads(result.stdout)["errors"]),
                                    result.stdout)
                    with self.assertRaisesRegex(ValueError, error):
                        verify_runtime(Inputs(), root, target.name, manifest,
                                       self.load(target / "qualification.json"), previous)

    def test_model_change_admits_only_a_passing_frozen_card_and_seal(self):
        from aggregate_qualification import admit, aggregate
        from release_plan import initial_plan
        from verify_release import MODEL_CHANGE_FILES, check_model_change
        import test_quality_screen_model_change as fixture

        root, source, target, _, _, _ = self.stage_qwen4()
        gate = fixture.gate
        evidence = root / "comparison"
        evidence.mkdir()
        comparison_path = evidence / "rtx5090-model-change-plan.json"
        custody_path = evidence / "rtx5090-model-change-custody.json"
        card_path = evidence / "rtx5090-model-change-card.json"
        plan = fixture.plan()
        manifest = self.load(target / "manifest.json")
        engine = manifest["components"]["ninfer"]
        profile = target / "profiles" / Path(manifest["product"]["profile"]).name
        old_manifest = self.load(source / "manifest.json")
        old_profile = source / "profiles" / Path(old_manifest["product"]["profile"]).name
        plan.update(release=target.name, predecessor_manifest_sha256=gate.file_sha(source / "manifest.json"))
        plan["subjects"]["incumbent"]["profile_sha256"] = gate.file_sha(old_profile)
        plan["subjects"]["candidate"] = {
            "model_id": manifest["runtime_identity"]["public_model_id"],
            "model_artifact_sha256": manifest["components"]["model"]["artifact_sha256"],
            "source_commit": engine["source_commit"], "image_reference": engine["oci_reference"],
            "binary_sha256": engine["server_binary_sha256"], "profile_sha256": gate.file_sha(profile),
            "config_sha256": manifest["runtime_identity"]["configuration_sha256"],
        }
        locations = {job: fixture.run_directory(evidence, plan, i, job, arm, kind)
                     for i, (job, arm, kind) in enumerate(gate.JOBS)}

        def write_card(comparison):
            self.save(comparison_path, comparison)
            plan_sha = gate.file_sha(comparison_path)
            self.save(custody_path, {"schema_version": 1, "plan_sha256": plan_sha, "captures": {job: {
                "hardware_id_sha256": comparison["hardware_id_sha256"],
                "receipt_sha256": gate.file_sha(Path(run) / "harnesses/capture-screen/receipt.json"),
                "server_sha256": gate.file_sha(Path(run) / "evidence/server.json"),
            } for job, run in locations.items()}})
            args = (comparison, plan_sha, locations, custody_path)
            with patch.dict(gate.quality.PREREGISTRATION, bootstrap_resamples=11):
                worksheet = gate.compare(*args)
                card = gate.compare(*args, fixture.QualificationTests.review(worksheet))
            self.save(card_path, gate.finite_json(card))
            return card

        passed = write_card(plan)
        self.assertEqual(passed["verdict"], "pass")
        plan_path = target / "plan.json"
        self.save(plan_path, initial_plan(root, target.name, recut=[
            f"rtx5090-container={engine['release_tag']}@{engine['source_commit']}"],
            decisions=[f"rtx5090-model-change-plan:scope:{gate.file_sha(comparison_path)}"]))
        admission = (root, target.name, plan_path, {})
        original = {path: path.read_bytes() for path in (comparison_path, custody_path, card_path)}
        qualified = target / "qualification.json"
        unadmitted_qualification = qualified.read_bytes()

        def refuse(message):
            with self.assertRaisesRegex(ValueError, message):
                admit(*admission, model_change=evidence)
            self.assertEqual(qualified.read_bytes(), unadmitted_qualification)

        diagnostic = write_card({**plan, "phase": "bring-up"})
        self.assertEqual(diagnostic["verdict"], "diagnostic")
        self.assertIs(diagnostic["comparison_passed"], True)
        refuse("requires a passing release-qualification card")
        receipt = Path(locations["B_determinism"]) / "harnesses/capture-screen/receipt.json"
        responses = receipt.parent / "quality/responses.jsonl"
        first, _, rest = responses.read_bytes().partition(b"\n")
        row = json.loads(first)
        row["content"] += " nondeterministic"
        atomic_write(responses, json.dumps(row).encode() + b"\n" + rest)
        receipt_document = self.load(receipt)
        receipt_document["files_sha256"][responses.name] = gate.file_sha(responses)
        self.save(receipt, receipt_document)
        failed = write_card(plan)
        self.assertEqual(failed["verdict"], "fail")
        refuse("requires a passing release-qualification card")

        for path, data in original.items():
            atomic_write(path, data)
        custody = self.load(custody_path)
        custody["captures"]["B1"]["hardware_id_sha256"] = "9" * 64
        self.save(custody_path, custody)
        self.save(card_path, {**self.load(card_path), "custody_sha256": gate.file_sha(custody_path)})
        refuse("independently recorded GPU custody differs")
        atomic_write(custody_path, original[custody_path])
        sealed = json.loads(original[card_path])
        sealed["candidate_seal"]["image_reference"] = "ghcr.io/alphastorm/ninfer-runtime@sha256:" + "8" * 64
        self.save(card_path, sealed)
        refuse("requires a candidate seal matching the measured release")
        atomic_write(card_path, original[card_path])
        admit(*admission, model_change=evidence)
        result = self.release_tool(root, target.name, "rebind_release", "--draft")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        publication, runtime_inputs = self.qwen4_publication_fixture(root, source, engine)
        aggregate(*admission, publication, runtime_inputs=runtime_inputs)
        result = self.release_tool(root, target.name, "rebind_release", "--draft")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.release_tool(root, target.name, "verify_release", "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIs(self.load(target / "manifest.json")["qualification"]["runtime_release_eligible"], True)
        for path, data in original.items():
            self.assertEqual((target / "qualification" / path.name).read_bytes(), data)

        original_profile = profile.read_bytes()
        old_proof = {key: original[evidence / name] for key, name in MODEL_CHANGE_FILES.items()}
        product_plan = self.load(plan_path)
        for template, _, _, _ in LONG_CONTEXT_TEMPLATES:
            with self.subTest(template=template):
                lane = self.load(ROOT / "profiles/rtx5090" / template)
                updated = json.loads(original_profile)
                runtime = manifest["runtime_identity"]
                apply_lane_template(updated, lane, runtime["deployment_profile"])
                self.save(profile, updated)
                new_config = configuration_identity(updated)
                self.assertNotEqual(runtime["configuration_sha256"], new_config)
                candidate = {**manifest, "runtime_identity": {
                    **runtime, **lane_runtime(lane), "configuration_sha256": new_config}}
                with self.assertRaisesRegex(ValueError, "deployment profile differs from the release"):
                    check_model_change(root, candidate, old_manifest, product_plan, old_proof)

                # A rewritten plan cannot reuse the 131K captures or the seal from their old card.
                subjects = {**plan["subjects"], "candidate": {**plan["subjects"]["candidate"],
                            "config_sha256": new_config, "profile_sha256": gate.file_sha(profile)}}
                new_plan = {**plan, "subjects": subjects}
                plan_bytes = json.dumps(new_plan).encode()
                plan_sha = hashlib.sha256(plan_bytes).hexdigest()
                with self.assertRaisesRegex(ValueError, "capture differs from candidate config_sha256"):
                    gate.compare(new_plan, plan_sha, locations, custody_path)

                custody = json.loads(old_proof["custody"])
                custody_bytes = json.dumps({**custody, "plan_sha256": plan_sha}).encode()
                card = json.loads(old_proof["card"])
                card.update(subjects=subjects, plan_sha256=plan_sha,
                            custody_sha256=hashlib.sha256(custody_bytes).hexdigest())
                card["candidate_seal"]["plan_sha256"] = plan_sha
                decision, = product_plan["decisions"]
                frozen = {**product_plan, "decisions": [{**decision, "sha256": plan_sha}]}
                with self.assertRaisesRegex(ValueError, "requires a candidate seal matching the measured release"):
                    check_model_change(root, candidate, old_manifest, frozen,
                                       {"plan": plan_bytes, "custody": custody_bytes, "card": json.dumps(card).encode()})

        # The independent profile bytes can change without changing any launch argument or
        # configuration identity. Neither composition nor verification may accept that drift.
        atomic_write(profile, original_profile + b"\n")
        with self.assertRaisesRegex(ValueError, "deployment profile differs from the release"):
            aggregate(*admission, publication, runtime_inputs=runtime_inputs)
        result = self.release_tool(root, target.name, "verify_release", "--json")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertTrue(any("deployment profile differs from the release" in error
                            for error in json.loads(result.stdout)["errors"]), result.stdout)

    def qwen4_publication_fixture(self, root, source, engine):
        """Rebind the published receipt shapes to the staged synthetic component."""
        source = source / "qualification"
        old = self.load(source / "runtime-publication.json")
        base = self.load(source / "runtime-artifacts.json")
        binary_name = engine["binary_archive_url"].rsplit("/", 1)[-1]
        publication = root / "runtime-publication.json"
        self.save(publication, {**old, "source_commit": engine["source_commit"], "binary_asset": binary_name,
                                "release_tag": engine["release_tag"], "runtime_release_tag": engine["runtime_receipt_release"],
                                "image_reference": engine["oci_reference"], "image_digest": engine["oci_manifest_digest"],
                                "binary_sha256": engine["binary_archive_sha256"]})
        runtime_inputs = {key: root / (f"runtime-{key.replace('_', '-')}.json")
                          for key in ("artifacts", "build_identity", "rc")}
        build_path = runtime_inputs["build_identity"]
        build = self.load(source / build_path.name)
        build.update(patch_stack_sha=engine["source_commit"], upstream_base_sha=engine["upstream_commit"])
        build["binaries"]["ninfer-serve"] = engine["server_binary_sha256"]
        self.save(build_path, build)
        self.save(runtime_inputs["rc"], {**self.load(source / "runtime-rc.json"), "source_commit": engine["source_commit"]})
        download = engine["repository"] + "/releases/download/"
        receipt_url = f"{download}{engine['runtime_receipt_release']}/ninfer-runtime-image-{engine['release_tag']}.json"
        assets = [row for row in base["assets"] if row["asset"] == "ninfer-runtime-base.json"]
        for url, digest, size in (
            (engine["binary_archive_url"], engine["binary_archive_sha256"], engine["binary_archive_bytes"]),
            (engine["sbom_url"], engine["sbom_sha256"], 1),
            (engine["source_archive_url"], engine["source_archive_sha256"], engine["source_archive_bytes"]),
            (engine["binary_archive_url"].removesuffix(".tar.gz") + ".SHA256SUMS", engine["checksums_sha256"], 1),
            (receipt_url, hashlib.sha256(publication.read_bytes()).hexdigest(), publication.stat().st_size),
        ):
            tag, name = url.removeprefix(download).split("/", 1)
            assets.append({"url": url, "release": tag, "asset": name, "sha256": digest, "bytes": size,
                           "public_api_size_digest_match": True, "local_mirror_match": True, "anonymous_download_match": True})
        base.update(source_commit=engine["source_commit"], image_digest=engine["oci_manifest_digest"],
                    packaged_server_sha256=engine["server_binary_sha256"], assets=assets,
                    package_files_sha256={binary_name.removesuffix(".tar.gz") + "/" + name: digest
                                          for name, digest in (
                                              ("build-identity.json", hashlib.sha256(build_path.read_bytes()).hexdigest()),
                                              ("bin/ninfer-serve", engine["server_binary_sha256"]))})
        self.save(runtime_inputs["artifacts"], base)
        return publication, runtime_inputs

    @staticmethod
    def load(path: Path) -> dict:
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def save(path: Path, value: dict) -> None:
        atomic_write_json(path, value)

    def mirror_predecessor(self, root: Path, source: Path) -> None:
        atomic_write(source / "COMPATIBILITY.md", render(self.load(source / "compatibility.json")))
        atomic_write(root / "compatibility.json", (source / "compatibility.json").read_bytes())
        atomic_write(root / "docs/COMPATIBILITY.md", (source / "COMPATIBILITY.md").read_bytes())

    @staticmethod
    def runtime_checksums(runtime: dict) -> bytes:
        archive = runtime["binary_archive_url"].rsplit("/", 1)[-1]
        sbom = runtime["sbom_url"].rsplit("/", 1)[-1]
        return (f"{runtime['binary_archive_sha256']}  {archive}\n"
                f"{runtime['sbom_sha256']}  {sbom}\n").encode("utf-8")

    def staging_copy(self, *, prepare_client_evidence: bool = True, source_release: str = SOURCE) -> Path:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for name in ("scripts", "profiles", "releases"):
            shutil.copytree(ROOT / name, root / name)
        # This fixture stages its chosen source as the immediate predecessor.
        # Later checked-in releases are not part of that historical starting state.
        source_version = product_version(source_release)
        assert source_version is not None
        for path in (root / "releases").iterdir():
            version = product_version(path.name)
            if version is not None and version > source_version:
                shutil.rmtree(path)
        for profile in ACCEPTED_PROFILES.glob("*.json"):
            shutil.copy2(profile, root / "profiles" / profile.name)
        if source_release in (SOURCE, "v0.10.0"):
            # Historical-source fixtures keep their real legacy provider epoch.
            if source_release == "v0.10.0":
                authority = self.load(root / "releases" / source_release / "compatibility.json")
                clients = {row["id"]: row["client_distribution"] for row in authority["profiles"]}
                profile_ids = {"manual-ssh-tunnel": "darwin-remote-ssh",
                               "native-windows-docker-local": "windows-docker-local"}
            for path in (root / "profiles").glob("*.json"):
                profile = self.load(path)
                profile["omp_provider"].pop("compat", None)
                profile["omp_provider"]["stateful_responses_environment"] = {"PI_OPENAI_STATEFUL": "1"}
                if source_release == "v0.10.0":
                    profile["client"] = clients[profile_ids[profile["installation_mode"]]]
                self.save(path, profile)
        shutil.copytree(ROOT / "docs" / "measurements", root / "docs" / "measurements")
        for document in ("QUICKSTART.md", "SECURITY.md", "BENCHMARKS.md"):
            (root / "docs" / document).write_text("# Staging fixture\n", encoding="utf-8")
        source = root / "releases" / source_release
        if not list((source / "profiles").glob("*.json")):
            # Older release trees predate snapshots; recover the real launch shape instead
            # of projecting whichever unrelated profile happens to be live today.
            commit = HISTORY.resolve_commits(source_release)[0]
            for profile in (root / "profiles").glob("*.json"):
                data = ((ACCEPTED_PROFILES / profile.name).read_bytes()
                        if source_release == CURRENT else subprocess.run(
                            ["git", "show", f"{commit}:profiles/{profile.name}"], cwd=ROOT,
                            capture_output=True, check=True,
                        ).stdout)
                snapshot = json.loads(data)
                if source_release in (SOURCE, "v0.10.0"):
                    snapshot["omp_provider"].pop("compat", None)
                    snapshot["omp_provider"].pop("ninfer_stateful_responses", None)
                    snapshot["omp_provider"]["stateful_responses_environment"] = {"PI_OPENAI_STATEFUL": "1"}
                self.save(source / "profiles" / profile.name, snapshot)
        if not prepare_client_evidence:
            self.mirror_predecessor(root, source)
            return root
        manifest = self.load(source / "manifest.json")
        pins = set()
        for path in (root / "releases").glob("*/manifest.json"):
            client = self.load(path)["components"]["omp"]
            if "distribution_kind" not in client:
                pins.update((client["upstream_tag"].removeprefix("v"),
                             client["source_commit"], client["upstream_commit"]))

        # This fixture carries runtime identity, not a claim about predecessor client proof.
        # Real old client evidence must fail the staging sweep, rather than be relabelled.
        def omit_client_evidence(value):
            if isinstance(value, dict):
                return {key: omit_client_evidence(item) for key, item in value.items()}
            if isinstance(value, list):
                return [omit_client_evidence(item) for item in value]
            if isinstance(value, str) and any(pin in value for pin in pins):
                return "Client evidence omitted from staging fixture."
            return value

        manifest["publication"] = omit_client_evidence(manifest["publication"])
        self.save(source / "manifest.json", manifest)
        for path in source.rglob("*.json"):
            if path.name not in {"manifest.json", "compatibility.json"}:
                self.save(path, omit_client_evidence(self.load(path)))
        # Redacting client-only evidence changes native summary bytes too. Keep
        # the predecessor's configuration proof hash-bound to those fixture bytes.
        for variant in manifest["components"].get("ninfer_variants", []):
            qualification = variant["qualification"]
            summary = root / qualification["summary"]
            qualification["sha256"] = hashlib.sha256(summary.read_bytes()).hexdigest()
        self.save(source / "manifest.json", manifest)
        for path in source.glob("*.md"):
            path.write_text("# Staging fixture\n", encoding="utf-8")
        compatibility = self.load(source / "compatibility.json")
        for profile in compatibility["profiles"]:
            profile["limitations"] = []
        self.save(source / "compatibility.json", compatibility)
        self.mirror_predecessor(root, source)
        return root

    def native_staging_copy(self) -> Path:
        # Keep published native receipt bytes and their bindings intact; only
        # release-note prose is outside this staging-mechanics fixture.
        root = self.staging_copy(prepare_client_evidence=False, source_release="v0.16.0")
        source = root / "releases/v0.16.0"
        for profile in (source / "profiles").glob("*.json"):
            shutil.copy2(profile, root / "profiles" / profile.name)
        for path in source.glob("*.md"):
            path.write_text("# Staging fixture\n", encoding="utf-8")
        self.mirror_predecessor(root, source)
        return root

    def stage(self, root: Path, descriptor: Path | None = DESCRIPTOR,
              *, require_clean_client: bool = False,
              source_release: str = SOURCE,
              config_sha: str | None = None,
              model_args: list[str] | None = None,
              dependency_args: list[str] | None = None) -> subprocess.CompletedProcess:
        ninfer = self.load(root / "releases" / source_release / "manifest.json")["components"]["ninfer"]
        command = [
            sys.executable, str(root / "scripts" / "stage_release.py"),
            "--from", source_release, "--release", TARGET,
            "--release-tag", ninfer["release_tag"],
            "--source-tag", ninfer["source_archive_url"].split("/")[-2],
            "--source-commit", ninfer["source_commit"],
            "--binary-sha", ninfer["server_binary_sha256"],
            "--archive-sha", ninfer["binary_archive_sha256"],
            "--source-archive-sha", ninfer["source_archive_sha256"],
            "--sbom-sha", ninfer["sbom_sha256"],
            "--image-digest", ninfer["oci_manifest_digest"],
            "--runtime-receipt-release", ninfer["runtime_receipt_release"],
            "--archive-name", ninfer["binary_archive_url"].rsplit("/", 1)[-1],
            *(["--config-sha", config_sha] if config_sha else
              [] if "--spec-cost-table" in (dependency_args or []) else ["--keep-deployment-profile"]),
        ]
        if descriptor is not None:
            command.extend(["--omp-component", str(descriptor)])
        if require_clean_client:
            command.append("--require-clean-client")
        command.extend(model_args or [])
        command.extend(dependency_args or [])
        return subprocess.run(command, cwd=root, capture_output=True, text=True)

    def test_optional_dependency_sbom_binds_only_the_selected_native_variant(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        previous = self.load(root / "releases" / CURRENT / "manifest.json")
        variant = previous["components"]["ninfer_variants"][-1]
        url = (f"https://github.com/alphastorm/ninfer/releases/download/"
               f"{variant['release_tag']}/{variant['package_name'].removesuffix('.tar.gz')}.cdx.json")
        pins = {"sbom_dependency_url": url, "sbom_dependency_sha256": "a" * 64}
        result = self.stage(root, None, source_release=CURRENT, dependency_args=[
            "--sbom-dependency-url", f"{variant['id']}={url}",
            "--sbom-dependency-sha256", f"{variant['id']}={'a' * 64}"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        staged = self.load(root / "releases" / TARGET / "manifest.json")
        for before, after in zip(previous["components"]["ninfer_variants"],
                                 staged["components"]["ninfer_variants"]):
            expected = {**before, **pins} if before["id"] == variant["id"] else before
            self.assertEqual({key: value for key, value in after.items() if key != "qualification"},
                             {key: value for key, value in expected.items() if key != "qualification"})
        self.assertEqual(self.load(root / "releases" / CURRENT / "manifest.json"), previous)

    def test_prepared_notes_gate_prose_and_new_profile_shape_survive_staging_and_promote_at_lane_pin(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        target = root / "releases" / TARGET
        target.mkdir()
        notes = "# Prepared fixture notes\nNo predecessor acceptance is claimed.\n"
        (target / "NINFER_RELEASE_NOTES.md").write_text(notes)
        self.save(target / "qualification.json", {
            "release": TARGET, "status": "preparation-only",
            "scope": "Fresh runtime and client acceptance required.",
            "interpretation": "No inherited observations.",
            "observed_gates": {"fresh_runtime": {"status": "pending"}},
            "documented_route_acceptance": {"status": "pending"},
        })
        # The real release becomes a full authority after staging. This fixture still
        # exercises the notes-only input contract, independently of that later posture.
        prepared_authority = {
            "artifact_type": "omp_ninfer_prepared_compatibility",
            "schema_version": 1,
            "product_release": TARGET,
            "status": "preparation-only",
            "runtime_contracts": self.load(
                ROOT / "releases/v0.13.0/compatibility.json")["runtime_contracts"],
        }
        self.save(target / "compatibility.json", prepared_authority)
        templates = root / "profiles" / "fixture-new-shape"
        templates.mkdir()
        for path in (ROOT / "profiles/v0.13.0").glob("*.json"):
            profile = self.load(path)
            profile["release"] = TARGET
            profile["server"]["deployment_profile"] = f"qwen38-5090-{TARGET}"
            arguments = profile["server"]["arguments"]
            arguments[arguments.index("--deployment-profile") + 1] = f"qwen38-5090-{TARGET}"
            config = configuration_identity(profile)
            arguments[arguments.index("--config-sha256") + 1] = config
            self.save(templates / path.name, profile)
        live = [root / "compatibility.json", *(root / "profiles").glob("*.json")]
        original = {path: path.read_bytes() for path in live}
        descriptor = ROOT / "docs/measurements/2026-10-25-omp-18126-client-components.json"
        result = self.stage(root, descriptor, source_release=CURRENT, config_sha=config,
                            dependency_args=["--prepared-draft", "--profile-template-dir", str(templates)])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((target / "NINFER_RELEASE_NOTES.md").read_text(), notes)
        self.assertEqual({path: path.read_bytes() for path in live}, original)
        for path in (target / "profiles").glob("*.json"):
            self.assertEqual(self.load(path)["server"]["checkpoint_host_directory"],
                             checkpoint_host_directory(TARGET))
        qualification = self.load(target / "qualification.json")
        self.assertEqual(qualification["observed_gates"], {"fresh_runtime": {"status": "pending"}})
        self.assertEqual(qualification["composition"]["local_release_packaging"]["status"], "pending")
        self.assertNotIn("publication_receipt", qualification["composition"]["local_release_packaging"])
        authority = self.load(target / "compatibility.json")
        self.assertEqual(authority["runtime_contracts"], prepared_authority["runtime_contracts"])
        for row in authority["profiles"]:
            self.assertEqual(row["runtime"]["session_checkpoints"]["store_mount"], "/checkpoints-v013")
            self.assertTrue(row["runtime"]["session_checkpoints"]["require_origin_auth"])
            self.assertEqual(row["runtime"]["speculative_backend"], "dflash2")
            self.assertEqual(row["runtime"]["draft_tokens"], 7)
        manifest_path = target / "manifest.json"
        manifest = self.load(manifest_path)
        shutil.copytree(ROOT / "examples/manual-tunnel", root / "examples/manual-tunnel")
        spec = importlib.util.spec_from_file_location("prepared_rebind", root / "scripts/rebind_release.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.promote_root(TARGET, manifest_path)
        for path in (root / "profiles").glob("*.json"):
            profile = self.load(path)
            self.assertEqual(profile["release"], TARGET)
            self.assertEqual(profile["server"]["status_schema_version"], 2)
            self.assertEqual(profile["server"]["checkpoint_mount_target"], "/checkpoints-v013")
            self.assertEqual(profile["server"]["checkpoint_host_directory"],
                             checkpoint_host_directory(TARGET))
            args = profile["server"]["arguments"]
            self.assertEqual(args[args.index("--binary-sha256") + 1],
                             manifest["components"]["ninfer"]["server_binary_sha256"])
            self.assertEqual(configuration_identity(profile), config)

    def test_prepared_draft_never_overwrites_an_existing_manifest(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        target = root / "releases" / TARGET
        target.mkdir()
        (target / "manifest.json").write_text('{"release":"already-staged"}')
        result = self.stage(root, None, source_release=CURRENT, dependency_args=["--prepared-draft"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(self.load(target / "manifest.json"), {"release": "already-staged"})

    def test_changed_source_archive_refuses_missing_derived_metadata_before_staging(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        result = self.stage(root, None, source_release=CURRENT, dependency_args=[
            "--source-tag", "v0.99.0-qwen38-5090-source.1", "--source-commit", "c" * 40])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("--source-archive and --checksums", result.stderr)
        self.assertFalse((root / "releases" / TARGET).exists())

    def test_changed_source_archive_derives_size_and_checksums_from_supplied_bytes(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        archive = root / "runtime-source-cccccccc.tar.gz"
        archive.write_bytes(b"new source archive fixture\n")
        checksum = root / "SHA256SUMS"
        source_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        runtime = self.load(root / "releases" / CURRENT / "manifest.json")["components"]["ninfer"]
        checksum.write_bytes(self.runtime_checksums(runtime))
        result = self.stage(root, None, source_release=CURRENT, dependency_args=[
            "--source-tag", "v0.99.0-qwen38-5090-source.1", "--source-commit", "c" * 40,
            "--source-archive-sha", source_sha, "--source-archive", str(archive),
            "--checksums", str(checksum)])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        runtime = self.load(root / "releases" / TARGET / "manifest.json")["components"]["ninfer"]
        self.assertEqual(runtime["source_archive_bytes"], archive.stat().st_size)
        self.assertEqual(runtime["checksums_sha256"], hashlib.sha256(checksum.read_bytes()).hexdigest())
        self.assertEqual(runtime["source_archive_sha256"], source_sha)

    def test_published_v0162_runtime_checksum_set_stages_without_a_source_entry(self) -> None:
        published = self.load(ROOT / "releases/v0.16.2/manifest.json")["components"]["ninfer"]
        sums = self.runtime_checksums(published)
        self.assertEqual(hashlib.sha256(sums).hexdigest(), published["checksums_sha256"])
        root = self.native_staging_copy()
        archive = root / f"runtime-source-{published['source_commit'][:8]}.tar.gz"
        archive.write_bytes(b"source archive bytes for the staging fixture\n")
        source_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        checksum = root / "SHA256SUMS"
        checksum.write_bytes(sums)
        result = self.stage(root, None, source_release="v0.16.0", dependency_args=[
            "--source-tag", published["source_archive_url"].split("/")[-2],
            "--source-commit", published["source_commit"],
            "--source-archive-sha", source_sha, "--source-archive", str(archive),
            "--checksums", str(checksum),
            "--archive-name", published["binary_archive_url"].rsplit("/", 1)[-1],
            "--archive-sha", published["binary_archive_sha256"],
            "--sbom-sha", published["sbom_sha256"],
        ])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        staged = self.load(root / "releases" / TARGET / "manifest.json")["components"]["ninfer"]
        self.assertEqual(staged["checksums_sha256"], published["checksums_sha256"])
        self.assertEqual(staged["source_archive_bytes"], archive.stat().st_size)
        self.assertEqual(staged["source_archive_sha256"], source_sha)

    def test_source_archive_hash_mismatch_or_partial_inputs_fail_before_staging(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        archive = root / "runtime-source-cccccccc.tar.gz"
        archive.write_bytes(b"new source archive fixture\n")
        checksum = root / "SHA256SUMS"
        runtime = self.load(root / "releases" / CURRENT / "manifest.json")["components"]["ninfer"]
        checksum.write_bytes(self.runtime_checksums(runtime).replace(
            runtime["binary_archive_sha256"].encode("utf-8"), b"a" * 64, 1))
        for arguments in (["--source-archive", str(archive)],
                          ["--checksums", str(checksum)],
                          ["--source-archive", str(archive), "--checksums", str(checksum)]):
            with self.subTest(arguments=arguments):
                result = self.stage(root, None, source_release=CURRENT, dependency_args=[
                    "--source-tag", "v0.99.0-qwen38-5090-source.1",
                    "--source-commit", "c" * 40,
                    "--source-archive-sha", hashlib.sha256(archive.read_bytes()).hexdigest(),
                    *arguments])
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                if len(arguments) == 4:
                    name = runtime["binary_archive_url"].rsplit("/", 1)[-1]
                    self.assertIn(f"--checksums entry {name} must match --archive-sha", result.stderr)
                self.assertFalse((root / "releases" / TARGET).exists())

    def test_runtime_checksums_require_binary_and_sbom_once(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        archive = root / "runtime-source-cccccccc.tar.gz"
        archive.write_bytes(b"new source archive fixture\n")
        source_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        checksum = root / "SHA256SUMS"
        runtime = self.load(root / "releases" / CURRENT / "manifest.json")["components"]["ninfer"]
        sums = self.runtime_checksums(runtime)
        binary, sbom = sums.splitlines(keepends=True)
        for label, contents in (
            ("missing binary", sbom),
            ("missing SBOM", binary),
            ("wrong binary hash", sums.replace(runtime["binary_archive_sha256"].encode(), b"a" * 64, 1)),
            ("wrong SBOM hash", sums.replace(runtime["sbom_sha256"].encode(), b"a" * 64, 1)),
            ("foreign names", f"{source_sha}  other-source.tar.gz\n".encode()),
            ("malformed entry", sums + b"not a checksum entry\n"),
            ("duplicate binary", sums + binary),
            ("duplicate SBOM", sums + sbom),
            ("duplicate extra", sums + (f"{source_sha}  extra.tar.gz\n".encode() * 2)),
        ):
            with self.subTest(mutation=label):
                checksum.write_bytes(contents)
                result = self.stage(root, None, source_release=CURRENT, dependency_args=[
                    "--source-tag", "v0.99.0-qwen38-5090-source.1", "--source-commit", "c" * 40,
                    "--source-archive-sha", source_sha, "--source-archive", str(archive),
                    "--checksums", str(checksum)])
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("--checksums", result.stderr)
                self.assertFalse((root / "releases" / TARGET).exists())

    def test_optional_source_checksum_entry_must_match_when_present(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        archive = root / "runtime-source-cccccccc.tar.gz"
        archive.write_bytes(b"new source archive fixture\n")
        source_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        checksum = root / "SHA256SUMS"
        runtime = self.load(root / "releases" / CURRENT / "manifest.json")["components"]["ninfer"]
        sums = self.runtime_checksums(runtime)
        entry = f"{source_sha}  {archive.name}\n".encode("utf-8")
        for label, source_entries, expected in (
            ("wrong source hash", f"{'a' * 64}  {archive.name}\n".encode(), 2),
            ("duplicate source", entry + entry, 2),
            ("matching optional source", entry, 0),
        ):
            with self.subTest(mutation=label):
                checksum.write_bytes(sums + source_entries)
                result = self.stage(root, None, source_release=CURRENT, dependency_args=[
                    "--source-tag", "v0.99.0-qwen38-5090-source.1", "--source-commit", "c" * 40,
                    "--source-archive-sha", source_sha, "--source-archive", str(archive),
                    "--checksums", str(checksum)])
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                if expected:
                    self.assertIn("--checksums", result.stderr)
                    self.assertFalse((root / "releases" / TARGET).exists())

    def test_staging_discards_predecessor_observed_gates_including_waivers(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        source = root / "releases" / CURRENT / "qualification.json"
        qualification = self.load(source)
        waiver = root / "releases" / CURRENT / "qualification/old-waiver.json"
        self.save(waiver, {"release": CURRENT, "decision": "predecessor only"})
        qualification["observed_gates"] = {
            "native_speed": {"status": "passed"},
            "restore_waiver": {"status": "waived-by-founder", "scope": "predecessor only",
                               "repository_path": f"releases/{CURRENT}/qualification/old-waiver.json",
                               "sha256": hashlib.sha256(waiver.read_bytes()).hexdigest()},
        }
        self.save(source, qualification)
        result = self.stage(root, None, source_release=CURRENT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        staged = self.load(root / "releases" / TARGET / "qualification.json")
        self.assertEqual(staged["observed_gates"], {})
        self.assertEqual(self.load(source), qualification)

    def test_partial_invalid_or_duplicate_dependency_pins_fail_before_staging(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        manifest = self.load(root / "releases" / CURRENT / "manifest.json")
        variant = manifest["components"]["ninfer_variants"][-1]
        key = variant["id"]
        url = (f"https://github.com/alphastorm/ninfer/releases/download/"
               f"{variant['release_tag']}/{variant['package_name'].removesuffix('.tar.gz')}.cdx.json")
        valid = ["--sbom-dependency-url", f"{key}={url}",
                 "--sbom-dependency-sha256", f"{key}={'a' * 64}"]
        cases = (valid[:2], valid[2:],
                 valid[:2] + ["--sbom-dependency-sha256", f"{key}={'A' * 64}"],
                 ["--sbom-dependency-url", f"{key}=https://example.invalid/dependencies.json", *valid[2:]],
                 valid + valid[:2], ["--sbom-dependency-url", f"unknown={url}", *valid[2:]])
        for arguments in cases:
            with self.subTest(arguments=arguments):
                result = self.stage(root, None, source_release=CURRENT, dependency_args=arguments)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertFalse((root / "releases" / TARGET).exists())

    def test_omitted_dependency_pins_preserve_an_existing_native_inventory(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        path = root / "releases" / CURRENT / "manifest.json"
        manifest = self.load(path)
        variant = manifest["components"]["ninfer_variants"][-1]
        variant.update(sbom_dependency_url=(
            f"https://github.com/alphastorm/ninfer/releases/download/"
            f"{variant['release_tag']}/{variant['package_name'].removesuffix('.tar.gz')}.cdx.json"),
            sbom_dependency_sha256="a" * 64)
        self.save(path, manifest)
        result = self.stage(root, None, source_release=CURRENT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        staged = self.load(root / "releases" / TARGET / "manifest.json")["components"]["ninfer_variants"][-1]
        for field in ("sbom_dependency_url", "sbom_dependency_sha256"):
            self.assertEqual(staged[field], variant[field])

    def model_arguments(self, model: dict) -> list[str]:
        return ["--model-revision", model["revision"],
                "--model-sha256", model["artifact_sha256"],
                "--model-bytes", str(model["artifact_bytes"])]

    @staticmethod
    def distinct_model(model: dict) -> dict:
        revision = hashlib.sha256((model["revision"] + "synthetic").encode()).hexdigest()[:40]
        return dict(
            model, revision=revision,
            artifact_url=model["artifact_url"].replace(model["revision"], revision),
            artifact_sha256=hashlib.sha256((model["artifact_sha256"] + "synthetic").encode()).hexdigest(),
            artifact_bytes=model["artifact_bytes"] + 1)

    def test_primary_model_change_preserves_native_packages_and_predecessor_model(self) -> None:
        source_release = "v0.10.0"  # Explicit native baseline, independent of root scope.
        root = self.staging_copy(source_release=source_release)
        source = root / "releases" / source_release
        previous = self.load(source / "manifest.json")
        immutable = [root / "compatibility.json", *(root / "profiles").glob("*.json"),
                     *source.rglob("*")]
        before = {path: path.read_bytes() for path in immutable if path.is_file()}
        model = self.distinct_model(previous["components"]["model"])
        native = previous["components"].get("native_model", previous["components"]["model"])
        result = self.stage(root, None, source_release=source_release, model_args=self.model_arguments(model))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        staged = root / "releases" / TARGET
        manifest = self.load(staged / "manifest.json")
        self.assertEqual(manifest["components"]["model"], model)
        self.assertEqual(manifest["components"]["native_model"], native)
        for current, old in zip(manifest["components"]["ninfer_variants"],
                                previous["components"]["ninfer_variants"]):
            self.assertEqual({k: v for k, v in current.items() if k != "qualification"},
                             {k: v for k, v in old.items() if k != "qualification"})
        authority = self.load(staged / "compatibility.json")
        self.assertEqual({row["runtime"]["model_sha256"] for row in authority["profiles"]},
                         {model["artifact_sha256"]})
        self.assertEqual({row["model_sha256"] for row in authority["runtime_variants"]},
                         {native["artifact_sha256"]})
        qualification = self.load(staged / "qualification.json")
        self.assertEqual(qualification["runtime_identity"]["model_artifact_sha256"], model["artifact_sha256"])
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_later_primary_change_keeps_an_existing_native_model(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        source = root / "releases" / CURRENT / "manifest.json"
        manifest = self.load(source)
        native = manifest["components"].setdefault("native_model", manifest["components"]["model"])
        manifest["components"]["model"] = self.distinct_model(manifest["components"]["model"])
        model = self.distinct_model(manifest["components"]["model"])
        self.save(source, manifest)
        result = self.stage(root, None, source_release=CURRENT, model_args=self.model_arguments(model))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        components = self.load(root / "releases" / TARGET / "manifest.json")["components"]
        self.assertEqual(components["native_model"], native)
        self.assertEqual(components["model"], model)

    def test_unchanged_model_does_not_add_redundant_native_model(self) -> None:
        for split in (False, True):
            with self.subTest(split=split):
                root = self.staging_copy(source_release=CURRENT)
                path = root / "releases" / CURRENT / "manifest.json"
                manifest = self.load(path)
                components = manifest["components"]
                native = components.get("native_model", components["model"])
                if split:
                    components["native_model"] = native
                    components["model"] = self.distinct_model(native)
                else:
                    components["model"] = native
                    components.pop("native_model", None)
                self.save(path, manifest)
                model = components["model"]
                result = self.stage(root, None, source_release=CURRENT, model_args=self.model_arguments(model))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                staged = self.load(root / "releases" / TARGET / "manifest.json")["components"]
                self.assertEqual(staged["model"], model)
                if split:
                    self.assertEqual(staged["native_model"], native)
                else:
                    self.assertNotIn("native_model", staged)

    def test_primary_returning_to_native_model_removes_the_override(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        path = root / "releases" / CURRENT / "manifest.json"
        manifest = self.load(path)
        model = manifest["components"].setdefault("native_model", manifest["components"]["model"])
        manifest["components"]["model"] = self.distinct_model(manifest["components"]["model"])
        self.save(path, manifest)
        result = self.stage(root, None, source_release=CURRENT, model_args=self.model_arguments(model))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        components = self.load(root / "releases" / TARGET / "manifest.json")["components"]
        self.assertNotIn("native_model", components)
        self.assertEqual(components["model"], model)

    def test_invalid_or_partial_model_override_fails_before_creating_release(self) -> None:
        model = self.load(ROOT / "tests/fixtures/dflash2-model.json")
        cases = (["--model-revision", model["revision"]],
                 self.model_arguments(dict(model, revision="z" * 40)),
                 self.model_arguments(dict(model, artifact_sha256="A" * 64)),
                 self.model_arguments(dict(model, artifact_bytes=0)))
        for arguments in cases:
            with self.subTest(arguments=arguments):
                root = self.staging_copy(source_release=CURRENT)
                result = self.stage(root, None, source_release=CURRENT, model_args=arguments)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertFalse((root / "releases" / TARGET).exists())

    def test_descriptor_replaces_client_and_discards_predecessor_acceptance(self) -> None:
        root = self.staging_copy()
        immutable = [root / "compatibility.json", *(root / "profiles").glob("*.json"),
                     *(root / "releases" / SOURCE).rglob("*")]
        before = {path: path.read_bytes() for path in immutable if path.is_file()}
        result = self.stage(root, require_clean_client=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        descriptor = self.load(DESCRIPTOR)
        staged = root / "releases" / TARGET
        manifest = self.load(staged / "manifest.json")
        for key, value in descriptor["omp"].items():
            self.assertEqual(manifest["components"]["omp"][key], value)
        self.assertNotIn("source_commit", manifest["components"]["omp"])
        compatibility = self.load(staged / "compatibility.json")
        platforms = ("darwin-arm64", "windows-x64", "linux-x64")
        for profile, platform in zip(compatibility["profiles"], platforms):
            self.assertEqual(profile["client_distribution"], descriptor["platforms"][platform])
            self.assertIsNone(profile["acceptance_receipt"])
            self.assertFalse(profile["installable"])
            self.assertEqual(profile["status"], "preview")
        self.assertFalse((staged / "acceptance").exists())
        staged_descriptor = self.load(staged / "qualification/client-components.json")
        self.assertEqual(staged_descriptor["release"], TARGET)
        self.assertEqual(staged_descriptor["platforms"], descriptor["platforms"])
        self.assertEqual(staged_descriptor["omp"]["binary_sha256"],
                         manifest["components"]["omp"]["binary_sha256"])
        qualification = self.load(staged / "qualification.json")
        self.assertNotIn("documented_route_acceptance", qualification["composition"])
        self.assertFalse(qualification["external_installation_qualified"])
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_upstream_descriptor_allows_unpromoted_platform_root_pins(self) -> None:
        root = self.staging_copy()
        for path in (root / "profiles").glob("*.json"):
            profile = self.load(path)
            profile["status"] = "public"
            self.save(path, profile)
        original = {path: path.read_bytes() for path in (root / "profiles").glob("*.json")}
        result = self.stage(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual({path: path.read_bytes() for path in original}, original)
        descriptor = self.load(DESCRIPTOR)
        for path in (root / "releases" / TARGET / "profiles").glob("*.json"):
            profile = self.load(path)
            platform = {"manual-ssh-tunnel": "darwin-arm64",
                        "native-windows-docker-local": "windows-x64"}[profile["installation_mode"]]
            self.assertEqual(profile["client"], descriptor["platforms"][platform])

    def test_predecessor_notes_stage_before_client_evidence_is_rewritten(self) -> None:
        root = self.staging_copy(prepare_client_evidence=False)
        path = root / "releases" / SOURCE / "manifest.json"
        manifest = self.load(path)
        # A stock-client target cannot retain a fork component tag; notes remain untouched
        # so this test still exercises the diagnostic sweep over predecessor client prose.
        manifest["publication"]["targets"] = ["Public product and stock client release"]
        self.save(path, manifest)
        result = self.stage(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stderr, r"NINFER_RELEASE_NOTES\.md:\d+: retains predecessor OMP identity")
        self.assertFalse((root / "releases" / TARGET / "acceptance").exists())

    def test_older_source_with_newer_native_shape_still_requires_a_screen(self) -> None:
        root = self.staging_copy()
        later = root / "releases" / CURRENT
        shutil.copytree(ROOT / "releases" / CURRENT, later)
        manifest = self.load(later / "manifest.json")
        variant = next(row for row in manifest["components"]["ninfer_variants"]
                       if row["id"] == "rtx4090-windows-native")
        variant["runtime_shape"] = {
            "speculative_backend": "dflash2",
            "fit": {"device_state_slots": 0, "admission_headroom_mib": 640,
                    "draft_mlp_device_format": "Q4_G64_FP16", "token_embedding_residency": "host-mapped"}}
        self.save(later / "manifest.json", manifest)
        self.mirror_predecessor(root, later)
        result = self.stage(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("rtx4090-windows-native.qualification.quality_screen is required", result.stdout)
        staged = self.load(root / "releases" / TARGET / "manifest.json")
        source = self.load(root / "releases" / SOURCE / "manifest.json")
        self.assertEqual(staged["components"]["ninfer_variants"][0]["package_sha256"],
                         source["components"]["ninfer_variants"][0]["package_sha256"])

    def test_staging_reports_leftover_predecessor_pins_without_failing(self) -> None:
        root = self.staging_copy()
        source = root / "releases" / SOURCE
        omp = self.load(source / "manifest.json")["components"]["omp"]
        pins = [omp["upstream_tag"], omp["component_release_tag"], omp["source_commit"],
                omp["artifact_url"]]
        (source / "operator-pins.txt").write_text("\n".join(pins), encoding="utf-8")
        result = self.stage(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for line, pin in enumerate(pins, 1):
            self.assertIn(f"operator-pins.txt:{line}: retains predecessor OMP identity {pin!r}", result.stderr)
        staged = self.load(root / "releases" / TARGET / "manifest.json")
        self.assertEqual(staged["components"]["omp"]["upstream_tag"],
                         self.load(DESCRIPTOR)["omp"]["upstream_tag"])

    def test_require_clean_client_rejects_pins_after_writing_the_draft(self) -> None:
        root = self.staging_copy()
        source = root / "releases" / SOURCE
        omp = self.load(source / "manifest.json")["components"]["omp"]
        (source / "operator-pin.txt").write_text(omp["source_commit"], encoding="utf-8")
        result = self.stage(root, require_clean_client=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("operator-pin.txt:1: retains predecessor OMP identity", result.stderr)
        self.assertIn("--require-clean-client: staged draft retains predecessor client pins", result.stderr)
        staged = self.load(root / "releases" / TARGET / "manifest.json")
        self.assertEqual(staged["components"]["omp"]["upstream_tag"],
                         self.load(DESCRIPTOR)["omp"]["upstream_tag"])

    def test_invalid_descriptor_fails_before_creating_release(self) -> None:
        root = self.staging_copy()
        descriptor = self.load(DESCRIPTOR)
        descriptor["platforms"]["linux-x64"].pop("asset_id")
        path = root / "invalid-client.json"
        self.save(path, descriptor)
        result = self.stage(root, path)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("linux-docker-local client_distribution.asset_id must be a positive integer",
                      result.stderr)
        self.assertFalse((root / "releases" / TARGET).exists())

    def test_a_new_profile_cannot_keep_the_source_configuration_identity(self) -> None:
        """The configuration identity hashes --deployment-profile. v0.8.3 was staged with
        v0.8.2's identity under a new profile name, and its launcher refused the candidate."""
        root = self.staging_copy()
        source = self.load(root / "releases" / SOURCE / "manifest.json")
        result = self.stage(root, config_sha=source["runtime_identity"]["configuration_sha256"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("pass --keep-deployment-profile", result.stderr)
        self.assertFalse((root / "releases" / TARGET).exists())

    def test_staging_without_descriptor_preserves_the_source_client(self) -> None:
        """Without a descriptor the staged client is the source release's, whatever its kind."""
        root = self.staging_copy(source_release=CURRENT)
        source = root / "releases" / CURRENT
        previous = self.load(source / "manifest.json")["components"]["omp"]
        clients = [row["client_distribution"] for row in self.load(source / "compatibility.json")["profiles"]]
        result = self.stage(root, None, source_release=CURRENT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        staged = root / "releases" / TARGET
        current = self.load(staged / "manifest.json")["components"]["omp"]
        for key in previous:
            if key != "compatibility_sha256":
                self.assertEqual(current[key], previous[key])
        self.assertEqual([row["client_distribution"]
                          for row in self.load(staged / "compatibility.json")["profiles"]], clients)

    def test_staging_without_descriptor_discards_predecessor_route_evidence(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        source = root / "releases" / CURRENT
        qualification = self.load(source / "qualification.json")
        reference = qualification["composition"]["documented_route_acceptance"]
        path = root / reference["repository_path"]
        # A byte rewrite (including platform newline conversion) cannot be carried as fresh
        # successor acceptance under the predecessor's recorded hash.
        path.write_bytes(path.read_bytes() + b"\n")
        qualification["documented_route_acceptance"] = {"status": "passed", "fresh_product_acceptance": True}
        self.save(source / "qualification.json", qualification)
        result = self.stage(root, None, source_release=CURRENT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        staged = self.load(root / "releases" / TARGET / "qualification.json")
        self.assertNotIn("documented_route_acceptance", staged["composition"])
        self.assertEqual(staged["documented_route_acceptance"]["status"], "pending")
        self.assertNotIn("fresh_product_acceptance", staged["documented_route_acceptance"])

    def test_staged_manifest_publishes_as_the_staged_release(self) -> None:
        """v0.8.5 and v0.8.6 were staged still targeting their predecessor's GitHub release."""
        root = self.staging_copy(source_release=CURRENT)
        result = self.stage(root, None, source_release=CURRENT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        targets = self.load(root / "releases" / TARGET / "manifest.json")["publication"]["targets"]
        releases = [target for target in targets if target.startswith("GitHub public release ")]
        self.assertEqual(releases, [f"GitHub public release {TARGET}"])

    def test_staging_carries_native_quality_and_fit_bindings(self) -> None:
        root = self.native_staging_copy()
        source_path = root / "releases/v0.16.0/manifest.json"
        source = self.load(source_path)
        result = self.stage(root, None, source_release="v0.16.0")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((root / "releases" / TARGET / "qualification/receipt-audit.json").exists())
        self.assertTrue((root / "releases/v0.16.0/qualification/receipt-audit.json").is_file())
        qualification = self.load(root / "releases" / TARGET / "qualification.json")
        self.assertNotIn("receipt_audit", qualification)
        staged = self.load(root / "releases" / TARGET / "manifest.json")
        for before, after in zip(source["components"]["ninfer_variants"],
                                 staged["components"]["ninfer_variants"]):
            for field in ("quality_screen", "fit"):
                with self.subTest(variant=before["id"], field=field):
                    self.assertEqual(after["qualification"].get(field),
                                     before["qualification"][field])
        self.assertEqual(self.load(source_path), source)

    def test_snapshot_without_templates_is_stamped_before_the_lane_cut(self) -> None:
        root = self.native_staging_copy()
        before = {path: path.read_bytes() for path in (root / "profiles").glob("*.json")}
        descriptor = ROOT / "docs/measurements/2026-10-25-omp-18126-client-components.json"
        result = self.stage(root, descriptor, source_release="v0.16.0")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        release = root / "releases" / TARGET
        for path in (release / "profiles").glob("*.json"):
            profile = self.load(path)
            self.assertEqual(profile["release"], TARGET)
            platform = {"manual-ssh-tunnel": "darwin-arm64",
                        "native-windows-docker-local": "windows-x64"}[profile["installation_mode"]]
            self.assertEqual(profile["client"], self.load(descriptor)["platforms"][platform])
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        shutil.copytree(ROOT / "examples/manual-tunnel", root / "examples/manual-tunnel")
        spec = importlib.util.spec_from_file_location("snapshot_rebind", root / "scripts/rebind_release.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.promote_root(TARGET, release / "manifest.json")
        for path in (release / "profiles").glob("*.json"):
            self.assertEqual(path.read_bytes(), (root / "profiles" / path.name).read_bytes())

    def test_snapshot_without_templates_refuses_an_unrepresentable_configuration(self) -> None:
        root = self.native_staging_copy()
        result = self.stage(root, None, source_release="v0.16.0", config_sha="f" * 64)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("--profile-template-dir", result.stderr)
        self.assertFalse((root / "releases" / TARGET).exists())

    def test_snapshot_without_templates_derives_the_renamed_deployment_identity(self) -> None:
        root = self.native_staging_copy()
        path = next((root / "releases/v0.16.0/profiles").glob("*.json"))
        profile = self.load(path)
        server = profile["server"]
        server["deployment_profile"] = f"qwen38-5090-{TARGET}"
        arguments = server["arguments"]
        arguments[arguments.index("--deployment-profile") + 1] = server["deployment_profile"]
        config = configuration_identity(profile)
        result = self.stage(root, None, source_release="v0.16.0", config_sha=config)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for path in (root / "releases" / TARGET / "profiles").glob("*.json"):
            staged = self.load(path)
            self.assertEqual(staged["server"]["deployment_profile"], server["deployment_profile"])
            self.assertEqual(configuration_identity(staged), config)
            args = staged["server"]["arguments"]
            self.assertEqual(args[args.index("--config-sha256") + 1], config)

    def test_staged_checkpoint_stores_validate_the_snapshot_not_the_unpromoted_root(self) -> None:
        for store in ("checkpoints-v013", checkpoint_host_directory(TARGET), "checkpoints-v098"):
            with self.subTest(root_store=store):
                root = self.native_staging_copy()
                profiles = sorted((root / "profiles").glob("*.json"))
                for path in profiles:
                    profile = self.load(path)
                    profile["server"]["checkpoint_host_directory"] = store
                    self.save(path, profile)
                original = {path: path.read_bytes() for path in profiles}
                result = self.stage(root, None, source_release="v0.16.0")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual({path: path.read_bytes() for path in profiles}, original)
                target = root / "releases" / TARGET / "profiles"
                for path in profiles:
                    staged = self.load(target / path.name)
                    self.assertEqual(staged["server"]["checkpoint_host_directory"],
                                     checkpoint_host_directory(TARGET))
                    self.assertEqual(staged["server"]["checkpoint_mount_target"], "/checkpoints-v013")
                    self.assertEqual(configuration_identity(staged), configuration_identity(self.load(path)))
                # Draft validation owns the prospective snapshot, not the unpromoted root.
                snapshot = target / profiles[0].name
                damaged = self.load(snapshot)
                damaged["server"]["checkpoint_host_directory"] = "checkpoints-v098"
                self.save(snapshot, damaged)
                check = subprocess.run(
                    [sys.executable, str(root / "scripts/verify_release.py"),
                     "--release", TARGET, "--json"], cwd=root, capture_output=True, text=True)
                self.assertEqual(check.returncode, 1, check.stdout + check.stderr)
                self.assertTrue(any("checkpoint host directory must be "
                                    + checkpoint_host_directory(TARGET) in error
                                    for error in json.loads(check.stdout)["errors"]))

    def test_modern_successor_uses_the_real_phase_posture(self) -> None:
        from test_verify_lint_ready import stage_successor
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name) / "modern"
        subprocess.run(["git", "clone", "--quiet", "--shared", str(ROOT), str(root)],
                       check=True, capture_output=True)
        shutil.copytree(ROOT / "scripts", root / "scripts", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        release = stage_successor(root)
        self.assertGreaterEqual(product_version(release), (0, 20, 0))
        self.assertEqual(self.load(root / "releases" / release / "manifest.json")["status"], "draft")
        result = subprocess.run(
            [sys.executable, str(root / "scripts/verify_release.py"), "--release", release,
             "--lint-ready", "--check-pins", "--json"], cwd=root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_staged_native_manifest_refuses_removed_quality_and_fit_bindings(self) -> None:
        root = self.native_staging_copy()
        result = self.stage(root, None, source_release="v0.16.0")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        path = root / "releases" / TARGET / "manifest.json"
        manifest = self.load(path)
        for variant in manifest["components"]["ninfer_variants"]:
            for field in ("quality_screen", "fit"):
                variant["qualification"].pop(field, None)
        self.save(path, manifest)
        result = subprocess.run(
            [sys.executable, str(root / "scripts/verify_release.py"), "--release", TARGET,
             "--require-installable", "--json"],
            cwd=root, capture_output=True, text=True)
        report = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        for variant in manifest["components"]["ninfer_variants"]:
            for field in ("quality_screen", "fit"):
                with self.subTest(variant=variant["id"], field=field):
                    self.assertIn(
                        f"{variant['id']}.qualification.{field} must match the carried predecessor binding",
                        report["errors"])

    def test_staging_clears_predecessor_native_t1_parity(self) -> None:
        root = self.staging_copy(source_release=CURRENT)
        source_path = root / "releases" / CURRENT / "manifest.json"
        source = self.load(source_path)
        for variant in source["components"]["ninfer_variants"]:
            variant["qualification"]["t1_parity"] = {
                "path": f"releases/{CURRENT}/qualification/old-t1_parity.json", "sha256": "0" * 64}
        self.save(source_path, source)
        result = self.stage(root, None, source_release=CURRENT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        staged = self.load(root / "releases" / TARGET / "manifest.json")
        for variant in staged["components"]["ninfer_variants"]:
            self.assertNotIn("t1_parity", variant["qualification"])
        self.assertEqual(self.load(source_path), source)


if __name__ == "__main__":
    unittest.main()
