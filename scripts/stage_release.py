#!/usr/bin/env python3
"""Stage a new release tree from the previous one with a consistent hash chain.

Mechanizes the identity/hash plumbing that was executed by hand for v0.4.3 and
v0.4.4 (class closure: second manual run of the same sequence). It does NOT
author evidence: lane-receipt arcs, qualification gate numbers, CHANGELOG, and
doc prose remain the lead's job. What it owns:

  1. Copy releases/<from> -> releases/<release>.
  2. Rewrite the NInfer component pins in manifest.json (release tag, upstream
     and source commits, archive/binary/SBOM hashes, OCI digest, runtime receipt
     release, download URLs) and the runtime identity (deployment profile and
     configuration hash).
  3. Rewrite <from> -> <release> internal paths (variant qualification
     summaries and every provisional public URL).
  4. Rebase the release's compatibility.json (product_release, 5090 profile
     string, image digest, server binary, configuration hash).
  5. Rebase qualification.json identity and local-release-packaging pins.
     Schema-2 staged profiles use the successor's checkpoint host directory;
     the qualified container mount/configuration identity remains unchanged.
     Existing release-local snapshots are identity-stamped even without new
     templates; an unrepresentable configuration requires --profile-template-dir.
  6. Recompute the hash chain through `rebind_release.py --draft`: lane
     receipts -> compatibility variants/qualification/manifest bindings ->
     acceptance compatibility binding -> acceptance hash -> qualification
     hash -> manifest summary hash. The root authority and profiles stay on
     the previous release (staged-draft posture) until the cut.
  7. Run the release verifier; the only residue is the draft posture, the
     commit-bound public-URL set, and the tag allowlist entry.

The cut is `rebind_release.py --pin <commit> --stage lane`, which promotes the
root authority, profiles, and launcher pins, followed by the acceptance and
manifest pin stages.

With --omp-component, the JSON object contains an "omp" manifest component and a
"platforms" map of darwin-arm64/windows-x64/linux-x64 client_distribution rows.
Raw upstream binary hashes must equal their asset hashes. Client acceptance is
reset, never inherited. Root profiles are not promoted by staging. The completed
draft reports surviving predecessor pins as file:line warnings so the lead can
replace its prose and evidence; --require-clean-client makes those warnings a
staging failure. Ready verification rejects retired fork tags, source commits
and asset URLs.

An explicit --model-revision/--model-sha256/--model-bytes tuple changes the RTX 5090
model (repository and artifact name are retained; the URL is derived). Carried
native variants retain their effective predecessor model in components.native_model,
omitted when it equals the new primary model. Native package/model hashes never change.
Their quality-screen and fit bindings also carry unchanged, including predecessor paths;
they are not fresh admission proofs against the successor's predecessor.
Optional --sbom-dependency-url/--sbom-dependency-sha256 VARIANT=VALUE pairs attach
an additional native CycloneDX dependency inventory without replacing the file SBOM.
When the RTX 5090 source archive URL changes, --source-archive and --checksums must
supply the new local artifact bytes so their size and checksum-set digest can be
derived before staging. The checksum set binds the runtime archive and SPDX SBOM;
a source entry, when present, must also match. Predecessor observed gates, including waivers, are cleared;
only explicitly supplied successor --prepared-draft observed gates are retained.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_compatibility import OMP_PROFILE_PLATFORMS
import spec_cost_pins as pins
from release_profiles import (LANE_TEMPLATE, QWEN4_LONG_CONTEXT_LOG_SCHEMA, apply_lane_template,
                              lane_runtime, stamp_profile)
from rebind_release import save as save_profile
from verify_release import (
    ContractError,
    NINFER_VARIANT_IDS,
    SHA256SUMS_ENTRY_RE,
    client_identity_pins,
    client_pin_locations,
    effective_native_model,
    load_json,
    requires_model_change,
    validate_dependency_sbom,
    validate_model_component,
    validate_rtx5090_receipt_identity,
    lane_template_errors,
    validate_upstream_client_bindings,
    validate_upstream_omp_component,
    configuration_identity,
    argument_value,
    product_version,
)

ROOT = Path(__file__).resolve().parents[1]

# The four errors the URL-pin dance (rebind_release.py) resolves after commit;
# everything else is a staging defect this script must not leave behind.
PIN_RESIDUE = {
    "components.ninfer_variants.rtx3090-windows-native.qualification.public_url must bind an immutable product commit and path",
    "components.ninfer_variants.rtx4090-windows-native.qualification.public_url must bind an immutable product commit and path",
    "external acceptance public_url must bind an immutable product commit and path",
    "qualification.public_url must bind an immutable product commit and path",
}
# The root authority, matrix, and profiles stay on the previous release until the cut.
DRAFT_POSTURE_RESIDUE = {
    "profile: release must match the manifest",
    "profile: deployment_profile must match the manifest",
    "profiles/qwen38-rtx5090-manual-tunnel.json: release must match the manifest",
    "profiles/qwen38-rtx5090-manual-tunnel.json: deployment_profile must match the manifest",
    "root and release compatibility authorities must be byte-identical",
    "root and release compatibility matrices must be byte-identical",
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, indent=1) + "\n", encoding="utf-8")


def checkpoint_host_directory(release: str) -> str:
    version = product_version(release) or (0, 0, 0)
    if version[:2] < (0, 17):
        return "checkpoints-v013"
    major, minor, patch = version
    return f"checkpoints-v{major}{minor:02d}" + (f"-{patch}" if patch else "")


def rewrite_text(path: Path, replacements: dict[str, str]) -> int:
    text = original = path.read_text(encoding="utf-8")
    for old, new in replacements.items():
        text = text.replace(old, new)
    if text != original:
        path.write_text(text, encoding="utf-8")
    return sum(original.count(old) for old in replacements)


def load_omp_component(path: Path) -> dict:
    """Read {"omp": <components.omp>, "platforms": {<platform>: <client_distribution>}}.

    Platforms are darwin-arm64, windows-x64 and linux-x64. The omp object holds
    upstream provenance plus the primary raw binary; each platform row holds its
    own published asset. Compatibility bindings may be omitted: staging retains
    their provisional predecessor values and rebind recomputes the hash.
    """
    descriptor = load_json(path)
    omp = descriptor.get("omp")
    platforms = descriptor.get("platforms")
    if not isinstance(omp, dict):
        raise ValueError("OMP descriptor.omp must be a components.omp object")
    if not isinstance(platforms, dict) or set(platforms) != set(OMP_PROFILE_PLATFORMS.values()):
        raise ValueError("OMP descriptor.platforms must contain darwin-arm64, windows-x64 and linux-x64")
    if any(not isinstance(client, dict) for client in platforms.values()):
        raise ValueError("OMP descriptor platform client_distribution rows must be objects")
    errors: list[str] = []
    validate_upstream_omp_component(omp, errors)
    validate_upstream_client_bindings(omp, [
        {"id": profile_id, "client_distribution": platforms[platform]}
        for profile_id, platform in OMP_PROFILE_PLATFORMS.items()
    ], errors)
    if errors:
        raise ValueError("; ".join(errors))
    return descriptor


# Every release accepts its client platforms afresh. The sentence is generated from the selected
# client instead of being inherited with its version substituted.
CLIENT_ACCEPTANCE_LIMITATION_RE = re.compile(
    r"Fresh stock OMP \S+ platform and candidate-bound documented-route acceptance is required; "
    r"no predecessor client execution (?:is carried|transfers)\.")


def bind_upstream_client(compatibility: dict, descriptor: dict, release: str) -> None:
    omp = descriptor["omp"]
    composition = compatibility["composition"]
    for key in ("qualification_source_commit", "lifecycle_main_commit", "lifecycle_main_tree",
                "lifecycle_semantic_tree", "lifecycle_generated_lock_tree", "hosted_ci"):
        composition.pop(key, None)
    composition.update({
        "status": f"{release} upstream OMP {omp['upstream_tag']} client acceptance pending",
        "lifecycle_repository": omp["upstream_repository"],
        "lifecycle_source_release": f"{omp['upstream_repository']}/releases/tag/{omp['upstream_tag']}",
        "lifecycle_source_commit": omp["upstream_commit"],
        "request_compatibility_source_commit": omp["upstream_commit"],
        "composed_source_commit": omp["upstream_commit"],
    })
    for profile in compatibility["profiles"]:
        platform = OMP_PROFILE_PLATFORMS[profile["id"]]
        profile["client_distribution"] = descriptor["platforms"][platform]
        profile["acceptance_receipt"] = None
        profile["installable"] = False
        if profile["status"] == "qualified":
            profile["status"] = "preview"
        profile["blockers"] = [f"upstream OMP {omp['upstream_tag']} client acceptance is pending"]
        profile["limitations"] = [
            f"Fresh stock OMP {omp['upstream_tag'].removeprefix('v')} platform and candidate-bound "
            "documented-route acceptance is required; no predecessor client execution transfers.",
            *(value for value in profile.get("limitations", [])
              if CLIENT_ACCEPTANCE_LIMITATION_RE.fullmatch(value) is None)]


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--from", dest="source", required=True, metavar="vX.Y.Z",
                        help="previous release directory to stage from")
    parser.add_argument("--release", required=True, metavar="vX.Y.Z")
    parser.add_argument("--release-tag", required=True,
                        help="ninfer runtime release tag, e.g. v0.4.4-qwen38-5090-beta.1")
    parser.add_argument("--source-tag", required=True,
                        help="ninfer source release tag, e.g. v0.4.4-qwen38-5090-source.1")
    parser.add_argument("--source-commit", required=True, metavar="SHA40")
    parser.add_argument("--binary-sha", required=True, metavar="SHA256",
                        help="server binary sha256 inside the archive")
    parser.add_argument("--archive-sha", required=True, metavar="SHA256")
    parser.add_argument("--source-archive-sha", required=True, metavar="SHA256")
    parser.add_argument("--source-archive", type=Path, metavar="PATH",
                        help="local RTX 5090 source archive; required with --checksums when its URL changes")
    parser.add_argument("--checksums", type=Path, metavar="PATH",
                        help="local RTX 5090 checksum set; its SHA-256 is derived from these bytes")
    parser.add_argument("--sbom-sha", required=True, metavar="SHA256")
    parser.add_argument("--sbom-dependency-url", action="append", default=[], metavar="VARIANT=URL",
                        help="optional native dependency SBOM; repeat per native variant")
    parser.add_argument("--sbom-dependency-sha256", action="append", default=[], metavar="VARIANT=SHA256",
                        help="SHA-256 paired with each --sbom-dependency-url")
    parser.add_argument("--image-digest", required=True, metavar="sha256:...",
                        help="published OCI manifest digest")
    parser.add_argument("--runtime-receipt-release", required=True,
                        help="companion runtime-image receipt release tag")
    parser.add_argument("--archive-name", default=None,
                        help="binary archive asset name; default derives from the release")
    parser.add_argument("--keep-deployment-profile", action="store_true",
                        help="variant-only rebind: keep the prior 5090 deployment profile "
                             "(v0.4.2 precedent - the container identity does not advance)")
    parser.add_argument("--profile-from", default=None, metavar="vX.Y.Z",
                        help="release whose 5090 deployment profile is currently live, when a "
                             "variant-only rebind left it behind the source release")
    parser.add_argument("--config-sha", default=None, metavar="SHA256",
                        help="configuration identity of the new 5090 deployment profile as the "
                             "lifecycle tool computes it (required unless "
                             "--keep-deployment-profile)")
    parser.add_argument("--upstream-commit", default=None, metavar="SHA40",
                        help="new upstream base of the runtime fork; default keeps the source "
                             "release's")
    parser.add_argument("--model-revision", metavar="SHA40",
                        help="new RTX 5090 model revision; requires --model-sha256 and --model-bytes")
    parser.add_argument("--model-sha256", metavar="SHA256",
                        help="new RTX 5090 model artifact SHA-256")
    parser.add_argument("--model-bytes", type=int, metavar="BYTES",
                        help="new RTX 5090 model artifact size in bytes")
    parser.add_argument("--lane-receipt", type=Path, default=None, metavar="PATH",
                        help="the new release's RTX 5090 qualification receipt; installed as "
                             "releases/<release>/qualification/rtx5090.json before the hash "
                             "chain is computed, so the lane-receipt hash binds the real "
                             "evidence rather than the copied predecessor")
    parser.add_argument("--omp-component", type=Path, metavar="PATH",
                        help="upstream client JSON: omp manifest component plus platforms map "
                             "(darwin-arm64, windows-x64, linux-x64); requires fresh client acceptance")
    parser.add_argument("--require-clean-client", action="store_true",
                        help="after writing the draft, fail if any predecessor client pin remains; "
                             "otherwise report file:line warnings for the lead to resolve")
    parser.add_argument("--prepared-draft", action="store_true",
                        help="preserve pre-cut notes and qualification prose in an existing "
                             "notes-only release directory (never overwrite a manifest)")
    parser.add_argument("--profile-template-dir", type=Path,
                        help="new server-profile shapes; identity/client pins are filled from "
                             "this cut and templates are promoted only at the lane pin")
    parser.add_argument("--lane-template", type=Path,
                        help="shared RTX 5090 model, tuning, client and memory contract")
    parser.add_argument("--lifecycle-sha256", help="SHA-256 of tools/lifecycle/ninfer_container.py at --source-commit")
    parser.add_argument("--spec-cost-table", type=Path, help="raw bytes captured from the selected RTX 5090 profile")
    parser.add_argument("--spec-cost-capture", type=Path, help="public capture receipt for --spec-cost-table")
    parser.add_argument("--render-pin-profiles", type=Path,
                        help="render a private premeasurement pin tree, without staging a draft")
    args = parser.parse_args()
    pinned = args.spec_cost_table is not None
    if pinned != (args.spec_cost_capture is not None):
        parser.error("--spec-cost-table and --spec-cost-capture are required together")
    if pinned and not args.lane_template:
        parser.error("a spec cost capture requires an explicit pre-pin --lane-template")
    if args.render_pin_profiles and (not pinned or args.lane_receipt or args.prepared_draft):
        parser.error("--render-pin-profiles requires a pin before qualification and does not stage a draft")
    if args.require_clean_client and args.omp_component is None:
        parser.error("--require-clean-client requires --omp-component")
    omp_descriptor = None
    if args.omp_component is not None:
        try:
            omp_descriptor = load_omp_component(args.omp_component)
        except (ContractError, ValueError) as error:
            parser.error(f"--omp-component: {error}")
    if args.lane_receipt is not None and not args.lane_receipt.is_file():
        parser.error(f"missing lane receipt: {args.lane_receipt}")

    if not args.image_digest.startswith("sha256:"):
        parser.error("--image-digest must start with sha256:")
    for name in ("binary_sha", "archive_sha", "source_archive_sha", "sbom_sha"):
        value = getattr(args, name)
        if len(value) != 64:
            parser.error(f"--{name.replace('_', '-')} must be a 64-hex sha256")
    if args.keep_deployment_profile:
        if args.config_sha is not None:
            parser.error("--config-sha changes the deployment profile; drop --keep-deployment-profile")
    elif not (pins.is_sha(args.config_sha) or pinned and args.config_sha is None):
        parser.error("--config-sha must be a 64-hex sha256 (or pass --keep-deployment-profile)")
    if args.upstream_commit is not None and len(args.upstream_commit) != 40:
        parser.error("--upstream-commit must be a full 40-hex commit")

    src_dir = ROOT / "releases" / args.source
    dst_dir = ROOT / "releases" / args.release
    if not src_dir.is_dir():
        parser.error(f"missing source release tree: {src_dir}")
    prepared: dict[str, bytes] = {}
    if dst_dir.exists() and not args.render_pin_profiles:
        allowed = {"NINFER_RELEASE_NOTES.md", "qualification.json",
                   "compatibility.json", "COMPATIBILITY.md"}
        if (not args.prepared_draft or not dst_dir.is_dir()
                or any(not path.is_file() or path.name not in allowed
                       for path in dst_dir.iterdir())):
            parser.error(f"refusing to overwrite existing tree: {dst_dir}")
        prepared = {path.name: path.read_bytes() for path in dst_dir.iterdir()}
        if not prepared:
            parser.error("--prepared-draft requires prepared notes or gate prose")
    elif args.prepared_draft:
        parser.error("--prepared-draft requires a notes-only release directory")
    prepared_prose = json.loads(prepared["qualification.json"]) if "qualification.json" in prepared else None
    if prepared_prose is not None:
        allowed = {"artifact_type", "schema_version", "release", "status", "scope",
                   "interpretation", "observed_gates", "remaining_release_gates",
                   "documented_route_acceptance", "publication_authorized",
                   "external_installation_qualified"}
        if set(prepared_prose) - allowed or prepared_prose.get("release") != args.release:
            parser.error("prepared qualification must contain only this release's gate prose")
    prepared_contracts = None
    if "compatibility.json" in prepared:
        authority = json.loads(prepared["compatibility.json"])
        if (authority.get("artifact_type") != "omp_ninfer_prepared_compatibility"
                or authority.get("product_release") != args.release
                or authority.get("status") != "preparation-only"):
            parser.error("prepared compatibility must be this release's preparation-only contract")
        prepared_contracts = authority["runtime_contracts"]

    # The archive is named by the RUNTIME version embedded in the release tag, which can
    # trail the product release (e.g. product v0.4.6 shipping runtime v0.4.5).
    runtime_version = args.release_tag.split("-", 1)[0]
    family = "qwen4" if "-qwen4-5090-" in args.release_tag else "qwen38"
    lane = None
    lane_bytes = None
    if family == "qwen4" or args.lane_template:
        path = args.lane_template or src_dir / LANE_TEMPLATE
        if not path.is_file() or family != "qwen4":
            parser.error("a Qwen4 component and its --lane-template must be staged together")
        lane_bytes = path.read_bytes()
        lane = json.loads(lane_bytes)
        if errors := lane_template_errors(lane):
            parser.error("; ".join(errors))
        if (args.profile_template_dir or any(v is not None for v in
                (args.model_bytes, args.model_sha256, args.model_revision))):
            parser.error("the lane template owns the model and server shape")
        if args.lane_template and args.keep_deployment_profile:
            parser.error("--lane-template requires a new --config-sha")
        if args.lane_template and not re.fullmatch(r"[0-9a-f]{64}", args.lifecycle_sha256 or ""):
            parser.error("--lane-template requires --lifecycle-sha256 at the runtime source")
        if (args.lane_template and lane["request_log_schema_version"] == QWEN4_LONG_CONTEXT_LOG_SCHEMA
                and args.lane_receipt is None and not args.render_pin_profiles):
            parser.error("a long-context --lane-template requires its own --lane-receipt")
    if args.lifecycle_sha256 and not args.lane_template:
        parser.error("--lifecycle-sha256 requires --lane-template")
    request_log_schema = lane["request_log_schema_version"] if lane is not None else 30
    archive = args.archive_name or (
        f"ninfer-{family}-rtx5090-{runtime_version}-linux-x86_64-cuda13.1.tar.gz"
    )
    download = f"https://github.com/alphastorm/ninfer/releases/download/{args.release_tag}"
    source_manifest = load(src_dir / "manifest.json")
    if (pinned or "spec_cost_table" in source_manifest) and not args.render_pin_profiles and not args.lane_receipt:
        parser.error("staging or removing a spec cost pin requires a fresh --lane-receipt")
    source_archive_url = (
        f"https://github.com/alphastorm/ninfer/releases/download/"
        f"{args.source_tag}/runtime-source-{args.source_commit[:8]}.tar.gz"
    )
    source_runtime = source_manifest["components"]["ninfer"]
    if family == "qwen4" and "-qwen4-5090-" not in source_runtime["release_tag"] and not args.upstream_commit:
        parser.error("changing engine lines requires --upstream-commit; the native upstream base does not transfer")
    source_metadata = {}
    changed_source = source_archive_url != source_runtime["source_archive_url"]
    if changed_source or args.source_archive is not None or args.checksums is not None:
        if args.source_archive is None or args.checksums is None:
            parser.error("--source-archive and --checksums are required together to derive "
                         "source_archive_bytes and checksums_sha256 when the source URL changes")
        for path in (args.source_archive, args.checksums):
            if not path.is_file() or path.stat().st_size == 0:
                parser.error(f"missing or empty source metadata artifact: {path}")
        if sha256_file(args.source_archive) != args.source_archive_sha:
            parser.error("--source-archive bytes do not match --source-archive-sha")
        try:
            lines = args.checksums.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError) as error:
            parser.error(f"--checksums cannot be read: {error}")
        entries: dict[str, list[str]] = {}
        for line_number, line in enumerate(lines, 1):
            if not line:
                continue
            match = SHA256SUMS_ENTRY_RE.fullmatch(line)
            if match is None:
                parser.error(f"--checksums line {line_number} is not a SHA256SUMS entry")
            if match.group(2) in entries:
                parser.error(f"--checksums duplicate entry {match.group(2)}")
            entries.setdefault(match.group(2), []).append(match.group(1))
        for name, digest, flag in (
            (archive, args.archive_sha, "--archive-sha"),
            (archive.removesuffix(".tar.gz") + ".spdx.json", args.sbom_sha, "--sbom-sha"),
        ):
            if entries.get(name) != [digest]:
                parser.error(f"--checksums entry {name} must match {flag}")
        source_name = f"runtime-source-{args.source_commit[:8]}.tar.gz"
        if source_name in entries and entries[source_name] != [args.source_archive_sha]:
            parser.error(f"--checksums source archive entry {source_name} must match --source-archive-sha")
        source_metadata = {"source_archive_bytes": args.source_archive.stat().st_size,
                           "checksums_sha256": sha256_file(args.checksums)}
        if changed_source and any(source_metadata[key] == source_runtime.get(key) for key in source_metadata):
            parser.error("derived source_archive_bytes and checksums_sha256 must differ from "
                         "the predecessor when the source URL changes")
    dependency_pins: dict[str, dict[str, str]] = {}
    for field in ("sbom_dependency_url", "sbom_dependency_sha256"):
        for value in getattr(args, field):
            variant_id, separator, pin = value.partition("=")
            if not separator or variant_id not in NINFER_VARIANT_IDS or not pin:
                parser.error(f"--{field.replace('_', '-')} must be VARIANT=VALUE for a native variant")
            sbom_pins = dependency_pins.setdefault(variant_id, {})
            if field in sbom_pins:
                parser.error(f"duplicate --{field.replace('_', '-')} for {variant_id}")
            sbom_pins[field] = pin
    source_variants = {item["id"]: item for item in source_manifest["components"].get("ninfer_variants", [])}
    for variant_id, sbom_pins in dependency_pins.items():
        if variant_id not in source_variants:
            parser.error(f"dependency SBOM variant is absent from source release: {variant_id}")
        pin_errors: list[str] = []
        # Validate only the supplied pair: an inherited half must not complete an override.
        validate_dependency_sbom(
            {"release_tag": source_variants[variant_id]["release_tag"],
             "package_name": source_variants[variant_id].get("package_name"), **sbom_pins},
            f"components.ninfer_variants.{variant_id}", pin_errors)
        if pin_errors:
            parser.error("; ".join(pin_errors))
    model = source_manifest["components"]["model"]
    model_inputs = (args.model_revision, args.model_sha256, args.model_bytes)
    if lane is not None or any(value is not None for value in model_inputs):
        if lane is not None:
            model = dict(lane["model"])
        else:
            if any(value is None for value in model_inputs):
                parser.error("--model-revision, --model-sha256 and --model-bytes must be supplied together")
            model = dict(model, revision=args.model_revision, artifact_sha256=args.model_sha256,
                         artifact_bytes=args.model_bytes)
        model["artifact_url"] = (
            f"{model['repository']}/resolve/{model['revision']}/{model['artifact_name']}"
        )
        model_errors: list[str] = []
        validate_model_component(model, "components.model", model_errors, family=family)
        if model_errors:
            parser.error("; ".join(model_errors))
    model_changed = model != source_manifest["components"]["model"]
    old_client_pins = (
        client_identity_pins(source_manifest["components"]["omp"],
                             load(src_dir / "compatibility.json"))
        if omp_descriptor is not None else set()
    )
    # The previous release may itself have kept an older profile (v0.6.4 shipped
    # qwen38-5090-v0.6.3): a kept profile is the one the source manifest records, not one
    # derived from the source release number.
    profile_from = (
        f"{source_manifest['runtime_identity']['deployment_profile'].split('-5090-')[0]}-5090-{args.profile_from}" if args.profile_from
        else source_manifest["runtime_identity"]["deployment_profile"]
    )
    profile_to = (
        profile_from if args.keep_deployment_profile else f"{family}-5090-{args.release}"
    )
    config_sha = (
        source_manifest["runtime_identity"]["configuration_sha256"]
        if args.keep_deployment_profile else args.config_sha
    )
    profile_templates = {}
    if args.profile_template_dir is not None:
        if args.keep_deployment_profile:
            parser.error("--profile-template-dir requires a new --config-sha")
        for current in sorted((ROOT / "profiles").glob("*.json")):
            path = args.profile_template_dir / current.name
            if not path.is_file():
                parser.error(f"profile template missing: {path.name}")
            template = load(path)
            if template["server"]["deployment_profile"] != profile_to:
                parser.error(f"profile template deployment_profile must be {profile_to}")
            if configuration_identity(template) != config_sha:
                parser.error(f"profile template configuration hash mismatch: {path.name}")
            profile_templates[current.name] = template
    # The configuration identity hashes --deployment-profile, so a renamed profile cannot keep
    # the source's identity: v0.8.3 was staged that way and its launcher refused the candidate.
    if profile_to != profile_from and (
        config_sha == source_manifest["runtime_identity"]["configuration_sha256"]
    ):
        parser.error(f"--config-sha is {args.source}'s configuration identity, which hashes its "
                     f"deployment profile {profile_from}; to keep the configuration, pass "
                     "--keep-deployment-profile")
    # Without new shapes, the release-local snapshots are the source of truth, not
    # whichever release is currently promoted at the root.
    staged_profiles = profile_templates or {
        path.name: load(path) for path in sorted((src_dir / "profiles").glob("*.json"))}
    profile_manifest = {
        "release": args.release,
        "product": {"profile": source_manifest["product"]["profile"]},
        "components": {
            "model": model,
            "ninfer": {"server_binary_sha256": args.binary_sha, "source_commit": args.source_commit,
                       "upstream_commit": args.upstream_commit or source_runtime["upstream_commit"],
                       "oci_reference": pins.REFERENCE + args.image_digest, "oci_manifest_digest": args.image_digest},
            "omp": omp_descriptor["omp"] if omp_descriptor else source_manifest["components"]["omp"],
        },
        "runtime_identity": {"deployment_profile": profile_to, "configuration_sha256": config_sha,
                             **(lane_runtime(lane) if lane is not None else {})},
    }
    if pinned:
        try:
            table_bytes = pins.bounded_bytes(args.spec_cost_table)
            capture_bytes = pins.bounded_bytes(args.spec_cost_capture)
            profile_manifest["spec_cost_table"] = pins.pin_binding(profile_manifest, lane_bytes, table_bytes, capture_bytes)
        except (OSError, ValueError, KeyError, TypeError) as error:
            parser.error(str(error))
    clients = {row["id"]: row["client_distribution"]
               for row in load(src_dir / "compatibility.json")["profiles"]}
    if omp_descriptor:
        clients = {key: omp_descriptor["platforms"][platform]
                   for key, platform in OMP_PROFILE_PLATFORMS.items()}
    checkpoint_host = checkpoint_host_directory(args.release)
    for profile in staged_profiles.values():
        if lane is not None:
            apply_lane_template(profile, lane, profile_to)
        if pinned:
            profile["server"]["spec_cost_table"] = profile_manifest["spec_cost_table"]["table"]
        else:
            profile["server"].pop("spec_cost_table", None)
        if profile["server"].get("status_schema_version") == 2:
            profile["server"]["checkpoint_host_directory"] = checkpoint_host
        stamp_profile(profile, args.release, profile_manifest, clients)
    if pinned and config_sha is None:
        config_sha = configuration_identity(next(iter(staged_profiles.values())))
        profile_manifest["runtime_identity"]["configuration_sha256"] = config_sha
        for profile in staged_profiles.values():
            stamp_profile(profile, args.release, profile_manifest, clients)
    for name, profile in staged_profiles.items():
        if configuration_identity(profile) != config_sha:
            parser.error(f"profile snapshot {name} cannot represent --config-sha; "
                         "supply matching shapes with --profile-template-dir")
        if pinned and (profile["server"].get("checkpoint_mount_target") != pins.CHECKPOINT_MOUNT
                       or profile["server"].get("checkpoint_seccomp_sha256") != pins.CHECKPOINT_SECCOMP_SHA256):
            parser.error(f"profile snapshot {name} does not retain the pinned lifecycle checkpoint shape")

    def write_profiles(directory: Path) -> None:
        for name, profile in staged_profiles.items():
            output = directory / "profiles" / name
            output.parent.mkdir(exist_ok=True)
            save_profile(output, profile)

    def write_pin(directory: Path) -> None:
        (directory / pins.PIN_DIRECTORY).mkdir()
        (directory / pins.TABLE_ASSET).write_bytes(table_bytes)
        (directory / pins.CAPTURE_ASSET).write_bytes(capture_bytes)

    if args.render_pin_profiles:
        args.render_pin_profiles.mkdir(mode=0o700)
        output = args.render_pin_profiles / "releases" / args.release
        output.mkdir(parents=True)
        write_pin(output)
        write_profiles(output)
        (output / LANE_TEMPLATE).write_bytes(lane_bytes)
        dump(output / "manifest.json", profile_manifest)
        print(json.dumps({"configuration_sha256": config_sha,
                          "hardware_id_sha256": profile_manifest["spec_cost_table"]["hardware_id_sha256"],
                          **pins.subject_pin(profile_manifest["spec_cost_table"]),
                          "profiles_sha256": {name: sha256_file(output / "profiles" / name)
                                              for name in staged_profiles}}, sort_keys=True))
        return 0

    if pinned or request_log_schema == QWEN4_LONG_CONTEXT_LOG_SCHEMA:
        try:
            receipt = load_json(args.lane_receipt or src_dir / "qualification" / "rtx5090.json")
        except ContractError as error:
            parser.error(str(error))
        receipt_errors: list[str] = []
        validate_rtx5090_receipt_identity(profile_manifest, receipt, receipt_errors)
        if receipt_errors:
            parser.error("; ".join(receipt_errors))

    # 1. Copy the tree.
    shutil.copytree(src_dir, dst_dir, dirs_exist_ok=bool(prepared),
                    ignore=lambda directory, _: [pins.PIN_DIRECTORY] if Path(directory) == src_dir else [])
    if args.lane_template is not None:
        (dst_dir / LANE_TEMPLATE).write_bytes(lane_bytes)
    if pinned:
        write_pin(dst_dir)
    if "NINFER_RELEASE_NOTES.md" in prepared:
        (dst_dir / "NINFER_RELEASE_NOTES.md").write_bytes(prepared["NINFER_RELEASE_NOTES.md"])
    # A predecessor audit describes its staged bytes, not this successor's mutations.
    # Fresh composition owns the successor audit; staging cannot author its decisions.
    (dst_dir / "qualification/receipt-audit.json").unlink(missing_ok=True)

    # 2. Manifest component + identity pins.
    manifest_path = dst_dir / "manifest.json"
    manifest = load(manifest_path)
    manifest["release"] = args.release
    manifest.pop("spec_cost_table", None)  # A successor must present its own capture.
    if pinned:
        manifest["spec_cost_table"] = profile_manifest["spec_cost_table"]
    if model_changed:
        components = manifest["components"]
        native_model = effective_native_model(source_manifest)
        components["model"] = model
        if components.get("ninfer_variants") or "native_model" in components:
            if native_model == model:
                components.pop("native_model", None)
            else:
                components["native_model"] = native_model
    if omp_descriptor is not None:
        previous_omp = manifest["components"]["omp"]
        manifest["components"]["omp"] = {
            **{key: previous_omp[key] for key in (
                "compatibility_authority", "compatibility_url", "compatibility_sha256"
            ) if key in previous_omp},
            **omp_descriptor["omp"],
        }
    ninfer = manifest["components"]["ninfer"]
    old = {
        "digest": ninfer["oci_manifest_digest"],
        "binary": ninfer["server_binary_sha256"],
        "config": manifest["runtime_identity"]["configuration_sha256"],
    }
    ninfer.update({
        "release_tag": args.release_tag,
        "upstream_commit": args.upstream_commit or ninfer["upstream_commit"],
        "source_commit": args.source_commit,
        "source_archive_sha256": args.source_archive_sha,
        "server_binary_sha256": args.binary_sha,
        "binary_archive_url": f"{download}/{archive}",
        "binary_archive_sha256": args.archive_sha,
        "oci_reference": f"ghcr.io/alphastorm/ninfer-runtime@{args.image_digest}",
        "oci_manifest_digest": args.image_digest,
        "runtime_receipt_release": args.runtime_receipt_release,
        "sbom_url": f"{download}/{archive.removesuffix('.tar.gz')}.spdx.json",
        "sbom_sha256": args.sbom_sha,
        "source_archive_url": source_archive_url,
        **source_metadata,
    })
    manifest["runtime_identity"].update(profile_manifest["runtime_identity"])
    write_profiles(dst_dir)
    # A staged tree is a draft: the predecessor's acceptance does not carry, and the cut is
    # gated on a fresh composed acceptance against the published component.
    manifest["status"] = "draft"
    manifest["qualification"]["external_installation_passed"] = False
    model_comparison_pending = requires_model_change(manifest, source_manifest)
    if model_comparison_pending:
        manifest["qualification"]["runtime_release_eligible"] = False
    manifest["publication"]["blockers"] = [
        f"external-installation acceptance has not been rerun against the published "
        f"{args.release_tag} component and runtime image {args.image_digest[7:15]}; the "
        "composed acceptance receipt is absent until it is",
    ]
    manifest["publication"]["targets"] = [
        f"GitHub public release {args.release}" if target.startswith("GitHub public release ")
        else target for target in manifest["publication"].get("targets", [])
    ]
    manifest["publication"]["external_installation_qualified"] = False
    if prepared_prose is not None:
        manifest["qualification"]["runtime_release_eligible"] = False
        manifest["publication"]["targets"] = [
            f"GitHub public release {args.release}",
            f"NInfer RTX 5090 {args.release_tag}; image {args.image_digest}",
        ]
        if omp_descriptor is not None:
            manifest["publication"]["targets"].append(
                f"OMP client: unmodified upstream Oh My Pi "
                f"{omp_descriptor['omp']['upstream_tag']}; no client published here")
    # 3. Release-relative evidence paths move with the tree; the commit part of every public
    #    URL is provisional until the pin dance.
    for variant in manifest["components"].get("ninfer_variants", []):
        variant.update(dependency_pins.get(variant["id"], {}))
        qual = variant.get("qualification", {})
        # Native runtimes are carried by identity. Keep their quality-screen and fit
        # binding objects intact; a parity exemption remains predecessor-specific.
        qual.pop("t1_parity", None)
        for key in ("release_spec", "server_config"):
            reference = qual.get(key)
            if isinstance(reference, dict) and isinstance(reference.get("path"), str):
                reference["path"] = reference["path"].replace(
                    f"releases/{args.source}/", f"releases/{args.release}/")
        for key in ("summary", "public_url"):
            if isinstance(qual.get(key), str):
                qual[key] = qual[key].replace(f"/{args.source}/", f"/{args.release}/")
    manifest_qualification = manifest["qualification"]
    if isinstance(manifest_qualification.get("public_url"), str):
        manifest_qualification["public_url"] = manifest_qualification["public_url"].replace(
            f"/releases/{args.source}/", f"/releases/{args.release}/"
        )
    dump(manifest_path, manifest)

    # 4. The release's compatibility copy: pins, paths, and the primary identities. Receipt
    #    hashes and native variant rows are derived by rebind_release.py from the manifest.
    compat_path = dst_dir / "compatibility.json"
    lane_path = dst_dir / "qualification" / "rtx5090.json"
    if args.lane_receipt is not None:
        shutil.copyfile(args.lane_receipt, lane_path)
    rewrite_text(compat_path, {
        old["digest"]: args.image_digest,
        old["binary"]: args.binary_sha,
        old["config"]: config_sha,
        profile_from: profile_to,
        f'"product_release": "{args.source}"': f'"product_release": "{args.release}"',
        f"releases/{args.source}/": f"releases/{args.release}/",
    })

    # 5. Qualification identity + packaging pins.
    if omp_descriptor is not None:
        compatibility = load(compat_path)
        bind_upstream_client(compatibility, omp_descriptor, args.release)
        dump(compat_path, compatibility)
    if prepared_contracts is not None or profile_templates or lane is not None:
        compatibility = load(compat_path)
        if prepared_contracts is not None:
            compatibility["runtime_contracts"] = prepared_contracts
        if profile_templates or lane is not None:
            server = next(iter(staged_profiles.values()))["server"]
            for profile in compatibility["profiles"]:
                profile["runtime"].update(
                    speculative_backend=argument_value(server["arguments"], "--spec"),
                    draft_tokens=int(argument_value(server["arguments"], "--draft-tokens")),
                    status_schema_version=server.get("status_schema_version", 1),
                    request_log_schema_version=request_log_schema,
                    session_checkpoints={
                        **profile["runtime"].get("session_checkpoints", {}),
                        "store_mount": server["checkpoint_mount_target"],
                        "schema_version": 3,
                        "seccomp_profile": server["checkpoint_seccomp_profile"],
                        "seccomp_sha256": server["checkpoint_seccomp_sha256"],
                        "require_origin_auth": "--session-checkpoint-require-origin-auth" in server["arguments"],
                    })
                if lane is not None:
                    runtime = profile["runtime"]
                    runtime.update({key: manifest["runtime_identity"][key] for key in
                                    ("maximum_context_tokens", "maximum_concurrency", "kv_dtype")})
                    runtime.update(maximum_output_tokens=lane["maximum_output_tokens"],
                                   minimum_disk_gib=lane["minimum_disk_gib"])
                if args.lifecycle_sha256:
                    profile["lifecycle"].update(
                        script_url=f"https://raw.githubusercontent.com/alphastorm/ninfer/{args.source_commit}/tools/lifecycle/ninfer_container.py",
                        script_sha256=args.lifecycle_sha256)
            if args.lifecycle_sha256:
                compatibility["composition"]["ninfer_lifecycle_source_commit"] = args.source_commit
            if lane is not None:
                for contract in compatibility.get("runtime_contracts", []):
                    if contract["lane"].startswith("RTX 5090 "):
                        contract["request_log_schema_version"] = request_log_schema
        dump(compat_path, compatibility)

    qual_path = dst_dir / "qualification.json"
    qualification = load(qual_path)
    qualification["release"] = args.release
    qualification.pop("spec_cost_table", None)
    if pinned:
        qualification["spec_cost_table"] = manifest["spec_cost_table"]
    # Measurements and waivers belong to their original subject, not the copied tree.
    # Explicit successor observations can be supplied by the prepared-draft merge below.
    qualification["observed_gates"] = {}
    qualification.pop("receipt_audit", None)
    identity = qualification["runtime_identity"]
    if lane is not None:
        identity.update(manifest["runtime_identity"])
    identity.update({
        "upstream_commit": ninfer["upstream_commit"],
        "model_artifact_sha256": model["artifact_sha256"],
        "model_artifact_bytes": model["artifact_bytes"],
        "behavioral_source_commit": args.source_commit,
        "release_source_commit": args.source_commit,
        "release_source_archive_sha256": args.source_archive_sha,
        "release_server_binary_sha256": args.binary_sha,
        "configuration_sha256": config_sha,
        "deployment_profile": profile_to,
    })
    composition = qualification["composition"]
    behavioral = composition["behavioral_qualification"]
    behavioral["source_commit"] = args.source_commit
    behavioral["server_binary_sha256"] = args.binary_sha
    if lane_bytes is not None:
        behavioral["lane_template"] = {"repository_path": f"releases/{args.release}/{LANE_TEMPLATE}",
                                       "sha256": hashlib.sha256(lane_bytes).hexdigest()}
    else:
        behavioral.pop("lane_template", None)
    packaging = composition["local_release_packaging"]
    packaging.update({
        "release_source_commit": args.source_commit,
        "release_server_binary_sha256": args.binary_sha,
        "registry_reference": f"ghcr.io/alphastorm/ninfer-runtime@{args.image_digest}",
        "oci_manifest_digest": args.image_digest,
        "binary_package_sha256": args.archive_sha,
        "sbom_url": ninfer["sbom_url"],
        "sbom_sha256": args.sbom_sha,
        "component_release_url": (
            f"https://github.com/alphastorm/ninfer/releases/tag/{args.release_tag}"
        ),
    })
    qualification["external_installation_qualified"] = False
    composition["external_installation_acceptance"] = {
        "status": "pending",
        "note": (
            f"rerun against the published {args.release_tag} component (image "
            f"{args.image_digest[7:15]}) before the cut; the receipt lands at "
            f"releases/{args.release}/acceptance/composed-external-installation.json"
        ),
    }
    qualification["remaining_release_gates"] = [
        f"external-installation acceptance against the published {args.release_tag} "
        "component and runtime image"
    ]
    # Product-route evidence never carries into a successor, even when the OMP binary does.
    composition.pop("documented_route_acceptance", None)
    qualification["documented_route_acceptance"] = {"status": "pending"}
    if omp_descriptor is not None:
        qualification["remaining_release_gates"].append(
            "fresh upstream OMP platform and documented-route acceptance"
        )
    if prepared_prose is not None:
        qualification.update(prepared_prose)
        # Preparation carries prose, not the predecessor's build/download proofs.
        behavioral["status"] = "passed" if args.lane_receipt is not None else "pending"
        packaging["status"] = "pending"
        for field in ("anonymous_pull_verified", "anonymous_assets_verified", "checksums_verified",
                      "build_route_note", "anonymous_pull_evidence_source", "publication_receipt"):
            packaging.pop(field, None)
    if model_comparison_pending:
        qualification["status"] = "pending"
    dump(qual_path, qualification)
    if manifest["components"]["omp"].get("distribution_kind") == "upstream-release":
        compatibility = load(compat_path)
        dump(dst_dir / "qualification/client-components.json", {
            "artifact_type": "omp_ninfer_upstream_client_components", "schema_version": 1,
            "release": args.release,
            "omp": {key: value for key, value in manifest["components"]["omp"].items()
                    if key not in {"compatibility_authority", "compatibility_sha256"}},
            "platforms": {OMP_PROFILE_PLATFORMS[row["id"]]: row["client_distribution"]
                          for row in compatibility["profiles"]},
        })
    shutil.rmtree(dst_dir / "acceptance", ignore_errors=True)

    # 6. Hash chain in dependency order, release tree only: the root authority and profiles
    #    stay on the previous release until the cut (staged-draft posture).
    subprocess.run(
        [sys.executable, "scripts/rebind_release.py", "--release", args.release, "--draft"],
        cwd=ROOT, check=True,
    )

    # 7. Report client pins for the lead, then verify the staged-draft contract.
    leftovers = client_pin_locations(dst_dir, old_client_pins) if omp_descriptor else []
    for location in leftovers:
        print(f"warning: releases/{args.release}/{location}", file=sys.stderr)
    draft_residue = set(DRAFT_POSTURE_RESIDUE)
    if prepared_prose is not None:
        draft_residue.update({
            "qualification must record runtime-release-eligible",
            "qualification must record passing local release packaging",
        })
    # Root profiles remain on the live model even when staging an unchanged
    # historical model. Staged authority and qualification bindings must match.
    root_profiles = [("profile", dst_dir / manifest["product"]["profile"]),
                     *((f"profiles/{path.name}", path)
                       for path in (ROOT / "profiles").glob("*.json"))]
    for label, path in root_profiles:
        profile = load(path)
        server = profile["server"]
        # Only a valid predecessor store is draft residue. Staging writes the new
        # store into its own profiles; an unrelated root store remains a defect.
        if (server.get("status_schema_version") == 2
                and server.get("checkpoint_host_directory") in {
                    checkpoint_host_directory(profile["release"]), checkpoint_host}):
            draft_residue.add(
                f"{label}: checkpoint host directory must be {checkpoint_host}")
        if profile["model"]["artifact_sha256"] != model["artifact_sha256"]:
            if label == "profile":
                draft_residue.add("profile and manifest model hashes must match")
            for field in ("hash", "bytes"):
                draft_residue.add(f"{label}: model {field} must match the manifest")
    if omp_descriptor is not None:
        # As with runtime pins, root clients deliberately remain on the live release.
        for label, path in root_profiles:
            platform = {"manual-ssh-tunnel": "darwin-arm64",
                        "native-windows-docker-local": "windows-x64"}.get(
                            load(path).get("installation_mode"))
            draft_residue.add(
                f"{label}: client archive must match {platform} compatibility distribution")
    verify = subprocess.run(
        [sys.executable, "scripts/verify_release.py",
         "--release", args.release, "--json"],
        cwd=ROOT, capture_output=True, text=True,
        encoding="utf-8", errors="strict",
    )
    report = json.loads(verify.stdout)
    errors = report.get("errors", [])
    for warning in report.get("warnings", []):
        if warning.removeprefix(f"releases/{args.release}/") not in leftovers:
            print(f"warning: {warning}", file=sys.stderr)
    allowlist_error = "components.ninfer.release_tag is invalid"
    unexpected = [
        error for error in errors
        if error not in PIN_RESIDUE and error not in draft_residue
        and error != allowlist_error
    ]
    print(f"staged releases/{args.release} from releases/{args.source}")
    for error in errors:
        if error in PIN_RESIDUE:
            marker = "pin-dance"
        elif error in draft_residue:
            marker = "draft-posture"
        elif error == allowlist_error:
            marker = "allowlist"
        else:
            marker = "UNEXPECTED"
        print(f"  [{marker}] {error}")
    if args.require_clean_client and (leftovers or any(
            warning.startswith(f"releases/{args.release}/")
            for warning in report.get("warnings", []))):
        print("--require-clean-client: staged draft retains predecessor client pins", file=sys.stderr)
        return 1
    if unexpected:
        print("staging left unexpected verifier errors; fix before committing",
              file=sys.stderr)
        return 1
    print("remaining work, in order:")
    print(f"  1. check releases/{args.release}/plan.json with "
          f"scripts/release.py plan check --release {args.release}")
    print(f"  2. use scripts/release.py candidate --release {args.release} with the plan's "
          "private inputs to bind lane receipts, pin them, and retarget the guide once")
    print("  3. run reviews and documented-route acceptance from that guide candidate")
    print(f"  4. use scripts/release.py finalize --release {args.release} with the window, "
          "review, values, and completion-date inputs; the driver composes evidence, creates "
          "the ordered pins and audit, and runs the ready/pin gates")
    print("  Living release documents change only after publication; see docs/RELEASES.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
