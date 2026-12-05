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
from release_profiles import LANE_TEMPLATE, apply_lane_template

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

    def test_model_family_transition_stages_both_client_routes_and_keeps_native_weights(self):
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
        previous = self.load(src / "manifest.json")
        lane_file = root / "profiles/rtx5090/qwen4.json"
        lane = self.load(lane_file)
        profile_path = next((src / "profiles").glob("*.json"))
        profile = self.load(profile_path)
        apply_lane_template(profile, lane, f"qwen4-5090-{release}")
        config = configuration_identity(profile)
        tag = "v1.0.0-qwen4-5090-beta.1"
        stem = "ninfer-qwen4-rtx5090-v1.0.0-linux-x86_64-cuda13.1"
        archive = root / "runtime-source.tar.gz"
        archive.write_bytes(b"new engine source\n")
        checksums = root / "SHA256SUMS"
        checksums.write_text(f"{'4'*64}  {stem}.tar.gz\n{'5'*64}  {stem}.spdx.json\n")
        lifecycle = "e" * 64
        result = self.stage(root, None, source_release=source, config_sha=config, dependency_args=[
            "--release", release, "--release-tag", tag, "--source-tag", tag.replace("beta", "source"),
            "--archive-name", stem + ".tar.gz", "--archive-sha", "4"*64, "--sbom-sha", "5"*64,
            "--source-commit", "f"*40, "--upstream-commit", "9"*40, "--source-archive", str(archive),
            "--runtime-receipt-release", tag, "--image-digest", "sha256:"+"6"*64, "--binary-sha", "7"*64,
            "--source-archive-sha", hashlib.sha256(archive.read_bytes()).hexdigest(),
            "--checksums", str(checksums), "--lane-template", str(lane_file),
            "--lifecycle-sha256", lifecycle])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        target = root / "releases" / release
        manifest = self.load(target / "manifest.json")
        self.assertEqual(manifest["components"]["native_model"], previous["components"]["model"])
        self.assertEqual(manifest["components"]["ninfer"]["upstream_commit"], "9"*40)
        for row, old in zip(manifest["components"]["ninfer_variants"], previous["components"]["ninfer_variants"], strict=True):
            for key in ("id", "model_artifact_sha256", "release_tag", "source_commit", "package_sha256"):
                self.assertEqual(row[key], old[key])
        self.assertEqual(manifest["runtime_identity"]["public_model_id"], "q4-ninfer")
        self.assertEqual(self.load(target / LANE_TEMPLATE), lane)
        for row in self.load(target / "compatibility.json")["profiles"]:
            self.assertEqual(row["runtime"]["kv_dtype"], "fp8")
            self.assertEqual(row["runtime"]["request_log_schema_version"], 34)
            self.assertEqual(row["lifecycle"]["script_sha256"], lifecycle)
        for snapshot in (target / "profiles").glob("*.json"):
            self.assertEqual(configuration_identity(self.load(snapshot)), config)
            self.assertEqual(self.load(root / "profiles" / snapshot.name)["model"]["public_id"], "q38-ninfer")
        spec = importlib.util.spec_from_file_location("q4_rebind", root / "scripts/rebind_release.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.promote_root(release, target / "manifest.json")
        for route in ("manual-tunnel", "windows-docker-local"):
            fragment = (root / "examples" / route / "models.fragment.yml").read_text()
            self.assertIn("- id: q4-ninfer\n", fragment)
            self.assertIn('effortMap: {"minimal": "none"}', fragment)
            self.assertNotIn("qwen3", fragment)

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
            *(["--config-sha", config_sha] if config_sha else ["--keep-deployment-profile"]),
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
