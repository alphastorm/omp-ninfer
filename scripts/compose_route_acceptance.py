#!/usr/bin/env python3
"""Compose a release's route acceptance from its runner receipts and live-client evidence.

The documented routes run on real hosts: scripts/hosts/run-documented-route.{sh,ps1} write one
content-safe receipt per lane, and the published clients' structured live runs yield one
evidence record per client profile. This turns them into the release's acceptance files

  docs/measurements/<prefix>-<lane>-run.json              the runner receipts, byte for byte
  docs/measurements/<prefix>-acceptance-restoration.json
  releases/<release>/acceptance/<platform>-<version>.json  one per compatibility profile
  releases/<release>/acceptance/rtx4090-public-install.json
  releases/<release>/acceptance/documented-routes.json
  releases/<release>/acceptance/composed-external-installation.json

and moves the manifest, qualification (with the documented-route acceptance summary the ready gate
reads) and compatibility authority to the ready posture. Stock client identity comes from this
release's upstream manifest and compatibility profiles, never from a previous fork's receipts.
Installed binaries must match the published upstream assets. From v0.18.0, native captures
also retain their observed candidate_commit, release and client {version, binary_sha256};
the nested public install carries source {product_release, candidate_commit} and that client.
All receipts are assembled and checked in memory before the first public file is written.
Private observations, preparation, restoration and probe failures use explicit public-field
allowlists; omitted private details remain bound by a canonical parsed-capture SHA-256.

    python3 scripts/compose_route_acceptance.py --release v0.8.0 \\
        --candidate <40-hex> --as-of 2026-09-25 --measurement-prefix 2026-09-25-v080 \\
        --evidence /private/evidence.json \\
        --route rtx5090-container-host=/private/host.json --route ...

The evidence file is private (it names no secrets, but it is the operator's working record);
its schema is the EVIDENCE_KEYS below, and each platforms entry names the status (qualified or
preview) its profile takes, plus the original client probe's candidate and release: upstream
staging leaves every profile pending, so this is where the
accepted posture is decided. documented_routes.scope states what the accepted routes cover.
restoration is the restoration receipt's body in v0.14.0's shape (candidate_commit, rtx5090 and
one section per accepted native lane); every displaced incumbent must be observed back in place,
or nothing is written. An explicit --native-route-waiver LANE=REPO_PATH admits only a failed
post-route structured-outage or native-probes compaction campaign. Its documented blocks must
still pass unchanged, and its candidate policy and unwaived probes still pass; only native
observations, the public install and the wrapper restoration audit are replaced by a hash-bound
founder decision and lead recovery. A native-probes waiver identifies the compaction error,
timeout, HTTP status counts and any subsequent refused managed Stop; its compaction proof stays failed.
Its probe_projection_sha256.compaction must bind the canonical parsed-proof digest projected by
native_probe_summary, separately from the evidence_sha256 file-byte digest.
The collector's window-failure observations and digest must match that decision. Lead recovery
must prove a graceful empty Stop and the stopped owner's census power; the aggregate restoration
then says passed-with-founder-waiver, never passed.
Documented-route status stays passed, the native campaign stays failed, and external installation
is waived-by-founder, not passed. The immutable URL pins that follow are scripts/rebind_release.py's:
commit these files, then --stage platform, acceptance, manifest.
Before composition, qualification.observed_gates.g4_review must hash-bind this release's
review ledger; product_tooling.stage_commit is the frozen candidate every input must name.
This subject binding is not council approval or publication authorization.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from verify_release import (  # pyright: ignore[reportMissingImports]
    OMP_PROFILE_PLATFORMS, effective_native_model, validate_upstream_client_bindings,
    validate_upstream_omp_component, ga_release, product_version, OCI_DIGEST_RE,
    bound_file, native_profile, validate_native_route_waiver, validate_native_lead_recovery,
    validate_native_public_install_identity,
    frozen_product_candidate, validate_native_acceptance_subject, validate_observed_native_client,
    validate_native_installed_record,
    public_native_failure_summary,
    NATIVE_ROUTE_LANES as NATIVE_LANES,
    NATIVE_WAIVER_NON_CLAIM,
    ContractError, component_provenance, provenance_claim_errors,
)
from release_io import atomic_write, atomic_write_json
import spec_cost_pins as pins
from rebind_release import RAW  # pyright: ignore[reportMissingImports]
from compose_native_qualification import (
    first_release_rollback, native_probe_acceptance_errors, matches_native_configuration,
)

DOCUMENT = ROOT / "docs" / "QUICKSTART.md"
LANES = ("rtx5090-container-host", "rtx5090-macos-client", "rtx5090-windows-client")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
EVIDENCE_KEYS = ("platforms", "restoration", "documented_routes", "composed")
# What every live client run must have observed before its receipt can say passed.
LIVE_TRUE = ("typed_read_tool_calls", "linked_tool_results", "tool_result_marker",
             "exact_visible_final_answer", "agent_end", "continuation_exact_nonce",
             "runtime_identity_bound")
ACCEPTED_STATUSES = ("qualified", "preview")
# The restoration receipt's own fields: evidence cannot set them, so it cannot relabel itself.
RESTORATION_RECEIPT_FIELDS = ("artifact_type", "schema_version", "release", "as_of", "status",
                              "production_upgrade_activated",
                              "raw_private_paths_credentials_or_outputs_included")
# What the displaced RTX 5090 incumbent's restoration must have observed: the same immutable image
# healthy from Windows and WSL2 with its checkpoint mount, and the route's key, checkout,
# container, hold and directories undone. Its digest and unless-stopped policy are checked apart.
INCUMBENT_RESTORED = ("original_runtime_healthy", "original_image_retained",
                      "checkpoint_mount_retained", "windows_health_ok", "wsl_health_ok",
                      "documented_route_key_restored", "original_checkout_restored",
                      "route_container_absent", "window_hold_removed",
                      "documented_directories_restored")
# What each accepted native lane's restoration must have observed, beside its two audits.
NATIVE_RESTORED = ("public_install_restored", "canonical_cross_lane_census_identical",
                   "holds_and_client_files_unchanged", "documented_directory_presence_restored",
                   "documented_stage_restored")
NATIVE_AUDITS = ("restoration_checks", "final_audit_checks")
# What a native lane's own live run must have observed before its public-install receipt can
# back the composed tool, continuation and fail-closed claims.
NATIVE_OBSERVED = ("exact_tool_marker", "linked_tool_history", "exact_continuation_nonce",
                   "offline_request_failed_without_model_response",
                   "recovery_health_and_bound_runtime_identity_passed")
OCI_IMAGE_RE = re.compile(r"^[^@\s]+@sha256:[0-9a-f]{64}$")

_spec = importlib.util.spec_from_file_location("documented_route", ROOT / "scripts" / "documented_route.py")
assert _spec and _spec.loader
documented_route = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = documented_route  # dataclasses resolve their module by name
_spec.loader.exec_module(documented_route)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, document: Any) -> None:
    atomic_write_json(path, document)


def evidence_provenance_claim_errors(evidence: dict) -> list[str]:
    """Scan free prose before route validation or output staging can begin."""
    prose = {
        "documented_routes": {key: value for key, value in evidence.get("documented_routes", {}).items()
                              if key in ("scope", "mode", "document_change", "deferred_routes",
                                         "qualification_environment")},
        "composed": {key: value for key, value in evidence.get("composed", {}).items()
                     if key in ("qualification_note", "client_note", "limitations",
                                "runtime_qualification", "vision_scope", "mode")},
        "platforms": {key: {"limitations": value.get("limitations", [])}
                      for key, value in evidence.get("platforms", {}).items()},
    }
    for key in ("rtx3090", "rtx4090"):
        if key in evidence:
            prose[key] = {"limitations": evidence[key].get("limitations", [])}
    return provenance_claim_errors(prose, "evidence")


def relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"compose_route_acceptance: {message}")


def frozen_candidate(release: str, qualification: dict) -> str:
    """The hash-bound product review subject owns acceptance identity, not --candidate."""
    errors: list[str] = []
    candidate = frozen_product_candidate(ROOT, release, qualification, errors)
    require(candidate is not None and not errors, "; ".join(errors))
    return candidate


def rebind_composed_evidence(value: Any, hashes: dict[str, str]) -> None:
    """Refresh only references to artifacts this composition actually authors."""
    if isinstance(value, list):
        for child in value:
            rebind_composed_evidence(child, hashes)
    elif isinstance(value, dict):
        reference = value.get("repository_path")
        if isinstance(reference, str) and reference in hashes:
            value["sha256"] = hashes[reference]
        for child in value.values():
            rebind_composed_evidence(child, hashes)


def check_native_first_release(native: dict[str, Any], qualification: dict[str, Any]) -> None:
    first = first_release_rollback(qualification.get("rollback"))
    preparation = native["preparation"]
    observed = native["observations"].get("rollback", {})
    claims_first = preparation.get("lineage_mode") == "first_release" or observed.get("status") == "not_applicable"
    if first or claims_first:
        require(first and preparation.get("lineage_mode") == "first_release"
                and preparation.get("previous_release_present") is False
                and first_release_rollback(observed),
                "native first-release acceptance must prove no predecessor and preserve not_applicable rollback")


def check_route(lane: str, receipt: dict, candidate: str) -> None:
    """A route counts only when every documented block ran as bundled and passed."""
    require(receipt.get("artifact_type") == "omp_ninfer_documented_route_run",
            f"{lane}: not a documented-route runner receipt")
    require(receipt.get("lane") == lane, f"{lane}: receipt names lane {receipt.get('lane')!r}")
    require(receipt.get("status") == "passed", f"{lane}: route status is {receipt.get('status')!r}")
    # The runner records any test-only override it ran under. Such a run is not acceptance.
    require("test_overrides" not in receipt,
            f"{lane}: route ran under test overrides {receipt.get('test_overrides')!r}")
    expected = [step.slug for step in documented_route.LANES[lane]]
    steps = receipt.get("steps", [])
    require([step.get("slug") for step in steps] == expected,
            f"{lane}: executed steps {[s.get('slug') for s in steps]} differ from {expected}")
    for step in steps:
        # The pre-cut clone substitution is the only non-verbatim block a runner may record,
        # and it must say what it substituted.
        substituted = (step.get("slug") == "clone-and-verify"
                       and step.get("status") == "substituted"
                       and isinstance(step.get("substitution"), str)
                       and bool(step["substitution"].strip()))
        require(step.get("status") == "passed" or substituted,
                f"{lane}/{step.get('slug')}: {step.get('status')}")
        require(step.get("executed_sha256") == step.get("block_sha256"),
                f"{lane}/{step.get('slug')}: executed bytes differ from the bundled block")
    require(receipt.get("clone_commit") == candidate,
            f"{lane}: ran from {receipt.get('clone_commit')!r}, not candidate {candidate}")


def current_addresses(lane: str) -> list[dict]:
    return [{"slug": step.slug, "heading": step.heading, "index": step.index, "sha256": block.sha256}
            for step, block in documented_route.lane_blocks(DOCUMENT, lane)]


def check_live(profile: str, live: dict, manifest: dict) -> None:
    """The live run's own observations, never an exit status, decide a client receipt."""
    try:
        pins.require_observation(live, manifest.get("spec_cost_table", {}).get("table", {}).get("sha256"), profile)
    except ValueError as error:
        require(False, str(error))
    for key in LIVE_TRUE:
        value = live.get(key)
        require(value is True or (isinstance(value, int) and not isinstance(value, bool) and value >= 1),
                f"{profile}: live acceptance did not observe {key}")
    counts = live.get("event_counts", {})
    require(counts.get("tool_execution_start") == 1 and counts.get("tool_execution_end") == 1,
            f"{profile}: expected exactly one tool execution, saw {counts}")
    require(live.get("raw_transcript_included") is False, f"{profile}: raw transcript included")
    ninfer = manifest["components"]["ninfer"]
    identity = {
        "runtime_image_digest": ninfer["oci_manifest_digest"],
        "runtime_server_binary_sha256": ninfer["server_binary_sha256"],
        "runtime_configuration_sha256": manifest["runtime_identity"]["configuration_sha256"],
        "model_sha256": manifest["components"]["model"]["artifact_sha256"],
    }
    for key, value in identity.items():
        require(live.get(key) == value, f"{profile}: observed {key} {live.get(key)!r}, manifest {value}")
    closed = live.get("fail_closed", {})
    require(isinstance(closed.get("exit_code"), int) and closed["exit_code"] != 0,
            f"{profile}: fail-closed request did not fail")
    require(closed.get("no_model_response") is True and closed.get("only_selected_local_provider_observed") is True,
            f"{profile}: fail-closed request reached a model or another provider")


def check_native_observations(lane: str, observations: Any) -> None:
    """A native lane's own live run, never its exit status, decides its public-install receipt."""
    require(isinstance(observations, dict), f"{lane}: native acceptance observations are missing")
    for key in NATIVE_OBSERVED:
        require(observations.get(key) is True, f"{lane}: native acceptance did not observe {key}")
    calls = observations.get("server_tool_calls")
    require(isinstance(calls, int) and not isinstance(calls, bool) and calls >= 1,
            f"{lane}: native acceptance observed no server tool call")
    require(observations.get("cloud_fallback_observed") is False,
            f"{lane}: native acceptance did not rule out cloud fallback")
    install = observations.get("public_install")
    require(isinstance(install, dict) and install.get("status") == "passed",
            f"{lane}: the native public install did not pass")


def capture_digest(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def public_error(value: Any) -> dict:
    if isinstance(value, str):
        return {"kind": "client-error", "sha256": sha256(value.encode("utf-8"))}
    return public_projection(value, {"kind": frozenset(("client-error",)), "sha256": HASH})


def public_projection(value: Any, schema: Any) -> Any:
    """Only named fields and bounded scalar values cross the private/public boundary."""
    if isinstance(schema, dict):
        require(isinstance(value, dict), "public receipt section must be an object")
        return {key: public_projection(value[key], child) for key, child in schema.items() if key in value}
    if isinstance(schema, list):
        require(isinstance(value, list), "public receipt field must be a list")
        return [public_projection(child, schema[0]) for child in value]
    if isinstance(schema, re.Pattern):
        require(isinstance(value, str) and schema.fullmatch(value) is not None,
                "public receipt string does not match its bounded field vocabulary")
    elif isinstance(schema, frozenset):
        require(isinstance(value, (str, type(None))) and value in schema,
                "public receipt string is outside its field vocabulary")
    elif schema in (bool, int, float):
        require(type(value) is schema, "public receipt scalar has the wrong type")
    elif schema == (int, float):
        require(type(value) in (int, float) and math.isfinite(value),
                "public receipt number must be finite")
    else:
        return schema(value)
    return value


HASH = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"omp/\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?")
RELEASE = re.compile(r"v\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?")
STATUS = frozenset(("passed", "failed", "not_applicable", "not_exercised"))
CLIENT = {"version": VERSION, "binary_sha256": HASH}
INSTALLED = {"source_commit": COMMIT, "package_sha256": HASH,
             "binary_sha256": HASH, "config_sha256": HASH}
FAIL_CLOSED = {"exit_code": int, "no_model_response": bool,
               "only_selected_local_provider_observed": bool, "errors": [public_error]}
LIVE_FIELDS = {
    **{key: bool for key in LIVE_TRUE if key not in ("typed_read_tool_calls", "linked_tool_results")},
    "typed_read_tool_calls": int, "linked_tool_results": int, "omp_version": VERSION,
    "event_counts": {key: int for key in (
        "session", "agent_start", "turn_start", "message_start", "message_end", "message_update",
        "tool_execution_start", "tool_execution_end", "turn_end", "agent_end")},
    "raw_transcript_included": bool, "runtime_image_digest": re.compile(r"sha256:[0-9a-f]{64}"),
    **{key: HASH for key in ("runtime_server_binary_sha256", "runtime_configuration_sha256",
                             "model_sha256")},
    "fail_closed": FAIL_CLOSED,
    "documented_server_restart_nonce_returned": bool,
}
ROLLBACK = {"status": STATUS, "directions": int,
            "reason": frozenset(("first release of the lineage",)),
            **{key: re.compile(r"qwen38-(?:3090|4090)-native-v\d+\.\d+\.\d+-beta\.\d+(?:-[0-9a-f]+)?")
               for key in ("intermediate_release", "active_release")}}
ASSET = {"sha256": HASH, "bytes": int, "in_checksum_set": bool}
PUBLIC_INSTALL = {
    "status": STATUS, "source": {"product_release": RELEASE, "candidate_commit": COMMIT},
    "client": CLIENT,
    "integrity": {"checksum_set_sha256": HASH, "checksum_entries": int,
                  "all_manifest_assets_downloaded_from_public_urls": bool,
                  "all_manifest_asset_hashes_verified": bool,
                  "assets": {key: ASSET for key in (
                      "package", "sbom", "source_archive", "installer", "controller",
                      "gpu_owner_controller", "state_protection")}},
    "installed": {**INSTALLED, "server_binary_sha256": HASH,
                  "configuration_sha256": HASH, "matches_manifest": bool},
    "install": {"execution_source": frozenset(("downloaded-public-url",)),
                "outcome": frozenset(("already_installed", "already-installed-exact-bytes")),
                "package_sha256": HASH, "exact_qualified_bytes_accepted": bool,
                "lifecycle_pointers_changed": bool, "runtime_start_requested": bool,
                **{key: int for key in ("members_in_package", "members_compared", "mismatches")}},
    "smoke": {**{key: (int, float) for key in (
        "authenticated_status_http", "status_ms", "anonymous_status_http", "completion_http",
        "completion_ms", "completion_tokens")},
        "served_identity_matches_installed": bool, "output_sha256": HASH, "output_contains_marker": bool,
        "speculative_backend": frozenset(("mtp", "dflash2"))},
    "restoration": {"process_state": frozenset(("running", "stopped")),
                    "endpoint_state": frozenset(("ready", "unavailable")),
                    "prior_state_restored": bool, "power_limit_w": (int, float)},
}
PREPARATION = {
    "lineage_mode": frozenset(("first_release", "upgrade")), "previous_release_present": bool,
    **{key: bool for key in ("qualification_installed_instance_preserved", "documented_stage_preserved",
                             "two_gpu_host", "one_native_lane_at_a_time")},
    "shared_port": int,
}
OBSERVATIONS = {
    **{key: bool for key in (*NATIVE_OBSERVED, "cloud_fallback_observed", "documented_marker_bare_line")},
    "server_tool_calls": int, "local_reasoning_compatibility_retries": int,
    "continuation_reuse": frozenset(("private_endpoint", "none", "checkpoint")),
    "structured_client": LIVE_FIELDS, "rollback": ROLLBACK, "public_install": PUBLIC_INSTALL,
}
AUDIT_FIELDS = {key: bool for key in (
    "state_bytes_identical", "state_acl_identical", "root_acl_identical", "task_xml_identical",
    "task_ready", "no_process", "no_listener", "no_lease", "power_identical", "pointers_identical",
    "holds_identical", "client_files_identical", "support_identical", "support_inventory_identical",
    "directory_acls_identical", "directory_presence_identical", "pending_preserved_moves",
    "documented_stage_identical")}
LEAD_RESTORATION = {
    "status": frozenset(("restored-by-lead",)), "outcome": frozenset(("graceful",)),
    **{key: bool for key in ("runtime_record_absent", "gpu_owner_lease_absent", "all_native_tasks_ready")},
    **{key: int for key in ("sessions_refused", "server_processes", "port_18082_listeners")},
    "power_limit_w": (int, float),
}


def public_observations(value: Any) -> dict:
    schema = OBSERVATIONS if "structured_client" in value or "public_install" in value else LIVE_FIELDS
    return {**public_projection(value, schema), "capture_sha256": capture_digest(value)}


def public_restoration(value: dict, lanes: tuple[str, ...], waived: dict) -> dict:
    incumbent = value["rtx5090"]
    result = {"candidate_commit": value["candidate_commit"], "rtx5090": public_projection(incumbent, {
        **{key: bool for key in INCUMBENT_RESTORED},
        "restart_policy": frozenset(("unless-stopped",)), "window_hold_seconds": [(int, float)],
    }), "capture_sha256": capture_digest(value)}
    # Image aliases can name a private registry even when the digest is the public incumbent.
    result["rtx5090"]["original_image_digest"] = incumbent["original_image"].rsplit("@", 1)[1]
    for lane in lanes:
        if lane not in NATIVE_LANES:
            continue
        key = lane.removesuffix("-native")
        if lane in waived:
            result[key] = {**public_projection(value[key], LEAD_RESTORATION),
                           "founder_waiver": waived[lane]["founder_waiver"]}
        else:
            result[key] = public_projection(value[key], {
                "status": frozenset(("passed",)), **{key: bool for key in NATIVE_RESTORED},
                **{key: AUDIT_FIELDS for key in NATIVE_AUDITS}, "window_hold_seconds": (int, float),
                "power_limit_w": (int, float),
            })
    return result


def public_probes(value: dict, configuration: dict, variant: dict) -> dict:
    """Project even already-summarized probes: nested check maps/parameters are still untrusted."""
    model = configuration["public_model_id"]
    identity = {**{key: HASH for key in ("binary_sha256", "config_sha256", "model_artifact_sha256")},
                "model_id": frozenset((model,)), "source_dirty": bool}
    if "build_profile" in variant:
        identity["build_profile"] = frozenset((variant["build_profile"],))
    checks = {key: bool for key in (
        "logged_requests", "all_logged_requests_completed", "single_server_instance",
        "provider_limit_respected", "concurrency_expected", "every_turn_completed",
        "compactions_committed", "no_failed_compaction", "control_recalled_after_each_compaction",
        "one_session")}
    status = {"artifact_type": frozenset(("ninfer_server_status",)), "schema_version": int,
              "status": frozenset(("ok",)), "identity": identity,
              "runtime": {"max_context": int}, "scheduler": {"max_concurrency": int}}
    proof = {"sha256": HASH, "passed": bool,
             "model": frozenset((f"ninfer-native-{variant['id'].split('-')[0][3:]}/{model}",)),
             "omp": {"sha256": HASH, "version": VERSION},
             "checks": lambda child: None if child is None else public_projection(child, checks)}
    result = public_projection(value, {
        "fleet": {"sha256": HASH, "artifact_type": frozenset(("omp_ninfer_fleet_fanout_probe",)),
                  "identity": identity, "branches": int, "transient_retries": int,
                  "steps": [frozenset(("base_prefill", "warm_edit", "checkpoint_save", "session_delete",
                                      *(f"branch_{index}" for index in range(4))))]},
        "fanout": {"sha256": HASH, "artifact_type": frozenset(("omp_ninfer_concurrency_probe",)),
                   "ok": bool, "arguments": {"arm": frozenset((variant["id"].split("-")[0] + "-C2-acceptance",)),
                   "scenario": [frozenset(("fanout",))], "fanout_concurrency": int, "branches": int,
                   "model": frozenset((model,))},
                   "statuses": {"server_before": status, "server_after": status},
                   "scenarios": [{"name": frozenset(("fanout",)), "ok": bool,
                       "requests": [{"label": frozenset(("fanout-base", *(f"branch-{i}" for i in range(4)))),
                                     "ok": bool, "http_status": int,
                                     "submitted_monotonic_s": (int, float),
                                     "completed_monotonic_s": (int, float)}]}]},
        "parallel": {**proof, "artifact_type": frozenset(("omp_ninfer_parallel_proof",)),
                     "max_in_flight": int, "scenarios": [{
                         "scenario": frozenset(("subagents", "sessions")), "passed": bool,
                         "max_in_flight": int, "overlap_seconds": (int, float), "checks": checks}]},
        "compaction": {**proof, "artifact_type": frozenset(("omp_ninfer_long_session_proof",)),
                       "committed": int, "parameters": {
                           **{key: int for key in ("compactions", "seed", "filler_bytes", "plant_after")},
                           "restart": bool, "expect_method": frozenset((
                               None, "handoff", "snapcompact", "context-full", "shake"))}},
    })
    return {**result, "capture_sha256": capture_digest(value)}


def check_native_policy(release: str, variant: dict, native: dict, client_sha256: str,
                        *, waived_failed_compaction: bool = False) -> dict | None:
    if (product_version(release) or (0, 0, 0)) < (0, 16, 0):
        return None
    errors: list[str] = []
    configuration = native_profile(ROOT, release, variant, errors)
    require(configuration is not None and not errors, "; ".join(errors))
    require(matches_native_configuration(native.get("runtime_configuration"), configuration),
            f"{variant['id']}: acceptance must bind the candidate's actual runtime configuration")
    errors = native_probe_acceptance_errors(
        configuration, native.get("probe_acceptance"), variant, client_sha256,
        waived_failed_compaction=waived_failed_compaction)
    require(not errors, f"{variant['id']}: " + "; ".join(errors))
    return configuration


def positive_seconds(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def published_incumbent_digests(root: Path, release: str) -> set[str]:
    """Read eligible incumbent digests from older ready GA manifests, never operator evidence."""
    current = product_version(release)
    digests: set[str] = set()
    for path in (root / "releases").glob("*/manifest.json"):
        version = product_version(path.parent.name)
        if (not ga_release(path.parent.name) or version is None
                or current is None or version >= current):
            continue
        manifest = load(path)
        if manifest.get("status") != "ready":
            continue
        digest = manifest.get("components", {}).get("ninfer", {}).get("oci_manifest_digest")
        if isinstance(digest, str) and OCI_DIGEST_RE.fullmatch(digest) is not None:
            digests.add(digest)
    require(bool(digests), "restoration requires a published predecessor manifest "
            "with an RTX 5090 image digest")
    return digests


def check_restoration(restoration: Any, lanes: tuple[str, ...], candidate: str,
                      incumbent_digests: set[str], waived: dict[str, dict] | None = None) -> None:
    """Restoration requires every displaced incumbent back in place and every named native audit."""
    require(isinstance(restoration, dict) and bool(restoration), "restoration evidence is empty")
    overridden = sorted(set(restoration).intersection(RESTORATION_RECEIPT_FIELDS))
    require(not overridden, f"restoration evidence cannot set the receipt's own fields {overridden}")
    require(restoration.get("candidate_commit") == candidate,
            f"restoration ran for {restoration.get('candidate_commit')!r}, not candidate {candidate}")
    incumbent = restoration.get("rtx5090")
    require(isinstance(incumbent, dict), "restoration evidence needs the rtx5090 incumbent")
    for key in INCUMBENT_RESTORED:
        require(incumbent.get(key) is True, f"rtx5090 restoration did not observe {key}")
    image = incumbent.get("original_image")
    require(isinstance(image, str) and OCI_IMAGE_RE.fullmatch(image) is not None,
            "rtx5090 restoration must name the incumbent's digest-pinned image")
    require(image.rsplit("@", 1)[1] in incumbent_digests,
            "rtx5090 restored image must match a published ready GA predecessor digest")
    require(incumbent.get("restart_policy") == "unless-stopped",
            f"rtx5090 restoration left restart policy {incumbent.get('restart_policy')!r}, "
            "not unless-stopped")
    holds = incumbent.get("window_hold_seconds")
    require(isinstance(holds, list) and bool(holds) and all(positive_seconds(hold) for hold in holds),
            "rtx5090 restoration must record every production window's hold seconds")
    for lane in NATIVE_LANES:
        gpu = lane.removesuffix("-native")
        native = restoration.get(gpu)
        if lane not in lanes:
            require(native is None, f"restoration names undeclared native lane {gpu}")
            continue
        if waived and lane in waived:
            require(isinstance(native, dict) and native.get("status") == "restored-by-lead"
                    and native.get("founder_waiver") == waived[lane]["founder_waiver"],
                    f"{gpu} restoration must retain the founder-bound lead recovery, not a passed audit")
            errors: list[str] = []
            validate_native_lead_recovery(
                native, waived[lane]["stopped_owner_census"]["power_limit_w"],
                f"{gpu} lead restoration", errors)
            require(not errors, "; ".join(errors))
            continue
        require(isinstance(native, dict) and native.get("status") == "passed",
                f"{gpu} restoration did not pass")
        for key in NATIVE_RESTORED:
            require(native.get(key) is True, f"{gpu} restoration did not observe {key}")
        for key in NATIVE_AUDITS:
            checks = native.get(key)
            require(isinstance(checks, dict)
                    and all(checks.get(field) is True for field in AUDIT_FIELDS)
                    and all(value is True for value in checks.values()),
                    f"{gpu} restoration {key} did not all pass")
        require(positive_seconds(native.get("window_hold_seconds")),
                f"{gpu} restoration must record its window hold seconds")


def restoration_summary(restoration: dict, lanes: tuple[str, ...], path: str,
                        waived: dict[str, dict] | None = None) -> dict:
    """The qualification's restoration line, read from the evidence check_restoration accepted."""
    natives = {lane.removesuffix("-native"): restoration[lane.removesuffix("-native")]
               for lane in lanes if lane in NATIVE_LANES and lane not in (waived or {})}
    incumbent = restoration["rtx5090"]
    summary: dict[str, Any] = {
        "path": path,
        "status": "passed-with-founder-waiver" if waived else "passed",
        # The accepted window is the last: a corrected attempt follows the restored failure.
        "driver_hold_s": incumbent["window_hold_seconds"][-1],
        "production_upgrade_activated": False,
        "documented_directory_presence_restored": incumbent["documented_directories_restored"]
        and all(native["documented_directory_presence_restored"] for native in natives.values()),
    }
    if natives:
        summary["native_documented_stage_restored"] = all(
            native["documented_stage_restored"] for native in natives.values())
        summary["native_driver_window_s"] = {gpu: native["window_hold_seconds"]
                                             for gpu, native in natives.items()}
    if waived:
        summary["waived_native_campaigns"] = {
            lane: restoration[lane.removesuffix("-native")] for lane in waived}
    return summary


def platform_receipt(release: str, as_of: str, profile: dict, evidence: dict,
                     manifest: dict, candidate: str) -> dict:
    require(evidence.get("candidate") == candidate,
            f"{profile['id']}: live capture candidate must match the frozen product subject")
    require(evidence.get("release") == release,
            f"{profile['id']}: live capture release must match {release}")
    distribution = profile["client_distribution"]
    omp = manifest["components"]["omp"]
    errors: list[str] = []
    validate_upstream_omp_component(omp, errors)
    require(not errors, "; ".join(errors))
    require(distribution.get("distribution_kind") == "upstream-release",
            f"{profile['id']}: stock upstream client required")
    require(evidence.get("binary_sha256") == distribution["binary_sha256"],
            f"{profile['id']}: installed binary {evidence.get('binary_sha256')!r} is not the "
            "published client")
    check_live(profile["id"], evidence["live_acceptance"], manifest)
    require(evidence["live_acceptance"].get("omp_version") == f"omp/{omp['distribution_version']}",
            f"{profile['id']}: observed client version differs from the manifest")
    return {
        "schema_version": 1,
        "kind": "omp-ninfer-platform-acceptance-receipt",
        "receipt_id": f"{profile['id']}-{omp['upstream_commit'][:8]}-{distribution['asset_sha256'][:10]}-{release}",
        "product_release": release,
        "candidate_commit": candidate,
        "profile": profile["id"],
        "status": "passed",
        "as_of": as_of,
        "source": {"repository": omp["upstream_repository"], "tag": omp["upstream_tag"],
                   "commit": omp["upstream_commit"], "tree": omp["upstream_tree"]},
        "client": dict(distribution),
        "live_acceptance": {**public_observations(evidence["live_acceptance"]),
                            **({"spec_cost_table": evidence["live_acceptance"]["spec_cost_table"]}
                               if "spec_cost_table" in manifest else {})},
        "checks": {
            "new_client_asset_and_binary_identity": "passed",
            "new_client_clean_install": "passed",
            "new_client_version": "passed",
            "live_authenticated_tool_and_continuation": "passed",
            "fail_closed_route_configuration": "passed",
        },
        "safety": {
            "cloud_fallback_observed": False,
            "production_omp_activation_performed": False,
            "runtime_incumbent_restored": True,
            "private_fleet_projection_included": False,
        },
        "limitations": evidence["limitations"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--release", required=True)
    parser.add_argument("--candidate", required=True, help="40-hex commit every route ran from")
    parser.add_argument("--as-of", required=True, help="ISO date of the acceptance")
    parser.add_argument("--measurement-prefix", required=True,
                        help="docs/measurements file prefix, e.g. 2026-09-24-v074")
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--route", action="append", default=[], metavar="LANE=PATH",
                        help="runner receipt for each documented lane")
    parser.add_argument("--native-route-waiver", action="append", default=[],
                        metavar="LANE=REPO_PATH",
                        help="founder waiver for a failed post-route native campaign; route blocks must pass")
    args = parser.parse_args()
    require(COMMIT_RE.fullmatch(args.candidate) is not None, "--candidate must be a 40-hex commit")
    require(re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.as_of) is not None, "--as-of must be an ISO date")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", args.measurement_prefix) is not None,
            "--measurement-prefix must be a public filename prefix, not a path")
    pending: dict[Path, bytes] = {}

    def stage(path: Path, value: Any) -> None:
        pending[path] = (json.dumps(value, indent=2, allow_nan=False) + "\n").encode("utf-8")

    def staged_sha(path: Path) -> str:
        return sha256(pending[path])

    routes: dict[str, Path] = {}
    for item in args.route:
        lane, _, path = item.partition("=")
        require(lane in (*LANES, *NATIVE_LANES) and path, f"bad --route {item!r}")
        require(lane not in routes, f"duplicate --route {lane!r}")
        routes[lane] = Path(path)
    evidence = load(args.evidence)
    require(all(key in evidence for key in EVIDENCE_KEYS), f"evidence needs {', '.join(EVIDENCE_KEYS)}")

    release_root = ROOT / "releases" / args.release
    acceptance_root = release_root / "acceptance"
    measurements = ROOT / "docs" / "measurements"
    manifest_path = release_root / "manifest.json"
    qualification_path = release_root / "qualification.json"
    authority_path = ROOT / "compatibility.json"
    manifest = load(manifest_path)
    provenance = None
    if (product_version(args.release) or (0, 0, 0)) >= (0, 20, 0):
        claims = evidence_provenance_claim_errors(evidence)
        require(not claims, "; ".join(claims))
        try:
            provenance = component_provenance(ROOT, args.release, manifest)
        except ContractError as error:
            require(False, str(error))
    variant_ids = {v["id"] for v in manifest["components"].get("ninfer_variants", [])}
    lanes = LANES + tuple(lane for lane, variant in NATIVE_LANES.items() if variant in variant_ids)
    require(sorted(routes) == sorted(lanes), f"need one --route for each of {', '.join(lanes)}")
    waiver_paths = {}
    for item in args.native_route_waiver:
        lane, _, path = item.partition("=")
        require(lane in NATIVE_LANES and lane in lanes and path,
                f"bad --native-route-waiver {item!r}")
        require(lane not in waiver_paths, f"duplicate --native-route-waiver {lane!r}")
        waiver_paths[lane] = path
    require(not set(lanes).intersection(evidence["documented_routes"].get("deferred_routes", {})),
            "accepted routes cannot also be deferred")
    for lane in lanes:
        if lane in NATIVE_LANES:
            require(lane.removesuffix("-native") in evidence, f"evidence needs {lane.removesuffix('-native')}")
    for lane in NATIVE_LANES:
        key = lane.removesuffix("-native")
        require(key not in evidence or lane in lanes, f"undeclared native evidence: {key}")
    qualification = load(qualification_path)
    candidate = frozen_candidate(args.release, qualification)
    require(args.candidate == candidate, "--candidate does not match the frozen product subject")
    authority = load(authority_path)
    require(authority.get("product_release") == args.release,
            "the root compatibility authority is not this release; run the lane cut first")
    omp = manifest["components"]["omp"]
    errors: list[str] = []
    validate_upstream_omp_component(omp, errors)
    validate_upstream_client_bindings(omp, authority["profiles"], errors)
    require(not errors, "; ".join(errors))
    # Upstream staging leaves every profile pending, without a receipt or installability, so the
    # evidence decides each accepted status; check them all before anything is written.
    platform_receipts = {}
    for profile in authority["profiles"]:
        status = evidence["platforms"].get(profile["id"], {}).get("status")
        require(status in ACCEPTED_STATUSES,
                f"{profile['id']}: evidence must name status qualified or preview")
        require(status != "qualified"
                or profile.get("gpu_qualification", {}).get("status") == "qualified",
                f"{profile['id']}: qualified without a qualified GPU runtime")
        platform_receipts[profile["id"]] = platform_receipt(
            args.release, args.as_of, profile, evidence["platforms"][profile["id"]], manifest, candidate)
    native_model = effective_native_model(manifest)
    native_configurations = {}
    native_campaigns = {}
    waived = {}
    for lane in lanes:
        if lane not in NATIVE_LANES:
            continue
        native = evidence[lane.removesuffix("-native")]
        subject = {}
        if (product_version(args.release) or (0, 0, 0)) >= (0, 18, 0):
            errors = []
            validate_native_acceptance_subject(native, args.release, candidate, omp, lane, errors)
            require(not errors, "; ".join(errors))
            subject = {"candidate_commit": native["candidate_commit"], "release": native["release"],
                       "client": public_projection(native["client"], CLIENT),
                       "installed": public_projection(native.get("installed", {}), INSTALLED)}
        if lane not in waiver_paths:
            require(native.get("status", "passed") == "passed",
                    f"{lane}: failed native campaign requires an explicit founder waiver")
            native_campaigns[lane] = {"status": "passed", **subject}
            continue
        path = bound_file(ROOT, waiver_paths[lane])
        require(path is not None, f"{lane}: native campaign waiver file is missing")
        reference = {"repository_path": waiver_paths[lane], "sha256": sha256(path.read_bytes())}
        campaign = {"status": native.get("status"), **subject, "failed_phase": native.get("failed_phase"),
                    "founder_waiver": reference, "window_failure": native.get("window_failure"),
                    "stopped_owner_census": native.get("stopped_owner_census")}
        errors = []
        validate_native_route_waiver(ROOT, args.release, candidate, lane,
                                    campaign["failed_phase"], reference, errors,
                                    window_failure=campaign["window_failure"],
                                    stopped_owner_census=campaign["stopped_owner_census"],
                                    probe_acceptance=native.get("probe_acceptance"))
        require(not errors, "; ".join(errors))
        require(campaign["status"] == "failed" and native.get("founder_waiver") == reference,
                f"{lane}: waiver requires the failed campaign and matching founder binding")
        observations = native.get("observations", {})
        restored = evidence["restoration"].get(lane.removesuffix("-native"), {})
        require(not (observations.get("public_install", {}).get("status") == "passed"
                     and restored.get("status") == "passed"),
                f"{lane}: a passed native campaign cannot have a founder waiver")
        native_campaigns[lane] = waived[lane] = campaign
    for variant in manifest["components"].get("ninfer_variants", []):
        require(variant.get("model_artifact_sha256") == native_model.get("artifact_sha256"),
                f"{variant['id']}: runtime model must match the effective native model")
        native = evidence[variant["id"].split("-")[0]]
        lane = variant["id"].split("-")[0] + "-native"
        if (product_version(args.release) or (0, 0, 0)) >= (0, 18, 0):
            errors = []
            validate_native_installed_record(native.get("installed"), variant, lane, errors)
            require(not errors, "; ".join(errors))
        if lane not in waived:
            check_native_observations(variant["id"], native.get("observations"))
            errors = []
            validate_native_public_install_identity(
                native["observations"]["public_install"], variant, errors)
            if (product_version(args.release) or (0, 0, 0)) >= (0, 18, 0):
                install = native["observations"]["public_install"]
                source = install.get("source", {})
                require(native["observations"].get("structured_client", {}).get("omp_version")
                        == native["client"]["version"],
                        f"{lane}: structured_client.omp_version must match the observed stock client")
                require(source.get("product_release") == args.release,
                        f"{lane}: public-install source.product_release must match this release")
                require(source.get("candidate_commit") == candidate,
                        f"{lane}: public-install source.candidate_commit must match the frozen product subject")
                validate_observed_native_client(install.get("client"), omp, f"{lane} nested install", errors)
                validate_native_installed_record(install.get("installed"), variant,
                                                 f"{lane} nested install", errors)
            require(not errors, "; ".join(errors))
        native_configurations[variant["id"]] = check_native_policy(
            args.release, variant, native, manifest["components"]["omp"]["binary_sha256"],
            waived_failed_compaction=lane in waived and waived[lane]["failed_phase"] == "native-probes")
        lane_receipt = variant.get("qualification", {}).get("summary")
        receipt_path = ROOT / lane_receipt if lane_receipt and lane_receipt.startswith("releases/") else release_root / str(lane_receipt)
        check_native_first_release(native, load(receipt_path) if lane_receipt else {})
        if lane in waived and native_configurations[variant["id"]] is not None:
            waived[lane]["runtime_configuration"] = native_configurations[variant["id"]]
            waived[lane]["probe_acceptance"] = public_probes(
                native["probe_acceptance"], native_configurations[variant["id"]], variant)
    # The restoration receipt and every incumbent-restored claim below rest on this evidence.
    check_restoration(evidence["restoration"], lanes, candidate,
                      published_incumbent_digests(ROOT, args.release), waived)
    restoration = public_restoration(evidence["restoration"], lanes, waived)
    for lane, campaign in waived.items():
        failure = campaign["window_failure"]
        campaign["window_failure"] = {
            "projection_schema": 1, "sha256": failure["sha256"], "boundary": campaign["failed_phase"],
            "observed_summary": public_native_failure_summary(failure["observed_summary"]),
            "capture_sha256": capture_digest(failure),
        }
        campaign["stopped_owner_census"] = public_projection(campaign["stopped_owner_census"], {
            "sha256": HASH, "lane": frozenset(("rtx3090", "rtx4090")), "power_limit_w": (int, float)})
    scope = evidence["documented_routes"].get("scope")
    require(isinstance(scope, str) and bool(scope.strip()),
            "evidence documented_routes needs the scope the accepted routes cover")
    if provenance is not None:
        scope = provenance["statement"] + " " + scope
    waiver_limitations = [
        (f"{lane}: documented blocks passed, but the post-route native-probes compaction probe "
         if row["failed_phase"] == "native-probes" else
         f"{lane}: documented blocks passed, but the post-route {row['failed_phase']} managed Stop ")
        + "failed and was waived by the founder. " + NATIVE_WAIVER_NON_CLAIM + "; lead recovery is bound "
        "by the waiver." for lane, row in waived.items()]
    if waived:
        scope += " " + " ".join(waiver_limitations)
    acceptance_status = "waived-by-founder" if waived else "passed"

    # 1. Route runner receipts, checked and retained byte for byte in the write plan.
    receipts: dict[str, dict] = {}
    route_rows: dict[str, dict] = {}
    for lane in lanes:
        raw = routes[lane].read_bytes()
        receipt = json.loads(raw)
        check_route(lane, receipt, candidate)
        if lane == "rtx5090-macos-client":
            try:
                pins.require_observation(receipt, manifest.get("spec_cost_table", {}).get("table", {}).get("sha256"),
                                         "documented RTX 5090 restart")
            except ValueError as error:
                require(False, str(error))
        if lane in waived:
            waiver = load(ROOT / waived[lane]["founder_waiver"]["repository_path"])
            require(waiver["evidence_sha256"]["documented-route.json"] == sha256(raw),
                    f"{lane}: waiver must bind the original documented-route digest")
        receipts[lane] = receipt
        target = measurements / f"{args.measurement_prefix}-{lane}-run.json"
        pending[target] = raw
        route_rows[lane] = {
            "status": "passed",
            "steps": [step["slug"] for step in receipt["steps"]],
            "elapsed_s": round(sum(float(step["elapsed_seconds"]) for step in receipt["steps"]), 3),
            "receipt": relative(target),
            "sha256": sha256(raw),
        }
        if lane in NATIVE_LANES and "candidate_commit" in native_campaigns[lane]:
            route_rows[lane].update({field: native_campaigns[lane][field]
                                    for field in ("candidate_commit", "release", "client", "installed")})
            errors = []
            validate_native_acceptance_subject(receipt, args.release, candidate, omp, f"{lane} runner", errors)
            variant = next(item for item in manifest["components"]["ninfer_variants"]
                           if item["id"] == NATIVE_LANES[lane])
            validate_native_installed_record(receipt.get("installed"), variant, f"{lane} runner", errors)
            require(not errors, "; ".join(errors))
    executed_documents = {receipt["document_sha256"] for receipt in receipts.values()}
    require(len(executed_documents) == 1, f"routes ran different documents: {executed_documents}")
    executed_document = executed_documents.pop()
    addresses = {lane: current_addresses(lane) for lane in lanes}
    blocks_match = all(
        [row["sha256"] for row in addresses[lane]] == [step["block_sha256"] for step in receipts[lane]["steps"]]
        for lane in lanes
    )
    require(blocks_match, "a documented block changed after it was executed; rerun that route")
    current_document = sha256(DOCUMENT.read_bytes())

    # 2. Restoration receipt.
    restoration_path = measurements / f"{args.measurement_prefix}-acceptance-restoration.json"
    stage(restoration_path, {
        "artifact_type": "omp_ninfer_acceptance_restoration",
        "schema_version": 1,
        "release": args.release,
        "as_of": args.as_of,
        "status": "passed-with-founder-waiver" if waived else "passed",
        **restoration,
        "production_upgrade_activated": False,
        "raw_private_paths_credentials_or_outputs_included": False,
    })
    restoration_ref = {"repository_path": relative(restoration_path),
                       "sha256": staged_sha(restoration_path)}

    # 3. One platform receipt per client profile, named for its platform and the client version.
    platform_rows, platform_paths = [], []
    for profile in authority["profiles"]:
        platform_evidence = evidence["platforms"][profile["id"]]
        filename = f"{OMP_PROFILE_PLATFORMS[profile['id']]}-{omp['distribution_version']}.json"
        receipt = platform_receipts[profile["id"]]
        stage(acceptance_root / filename, receipt)
        digest = staged_sha(acceptance_root / filename)
        # This is product qualification metadata; stock OMP does not read the authority. The URL
        # names the candidate until rebind_release.py --stage platform pins the receipt's commit.
        status = platform_evidence["status"]
        profile.update(status=status, installable=status == "qualified", blockers=[])
        profile["acceptance_receipt"] = {
            "url": f"{RAW}/{candidate}/releases/{args.release}/acceptance/{filename}",
            "sha256": digest,
        }
        platform_rows.append({"profile": profile["id"], "sha256": digest})
        platform_paths.append(relative(acceptance_root / filename))

    # 4. The native lane's public-install receipt.
    windows = next(p for p in authority["profiles"]
                   if p["id"] == "windows-docker-local")
    native_refs: dict[str, dict] = {}
    for native_lane, native_variant in NATIVE_LANES.items():
        if native_lane not in lanes or native_lane in waived:
            continue
        gpu_lane = native_lane.removesuffix("-native")
        variant = next(v for v in manifest["components"]["ninfer_variants"] if v["id"] == native_variant)
        native = evidence[gpu_lane]
        native_path = acceptance_root / f"{gpu_lane}-public-install.json"
        stage(native_path, {
            "artifact_type": "omp_ninfer_native_public_install_acceptance",
            "schema_version": 1,
            "release": args.release,
            "lane": native_variant,
            "as_of": args.as_of,
            "status": "passed",
            "candidate_commit": candidate,
            "client": {
                **windows["client_distribution"],
                **(public_projection(native["client"], CLIENT) if "client" in native else
                   {"version": f"omp/{omp['distribution_version']}"}),
            },
            **({"installed": public_projection(native["installed"], INSTALLED)}
               if "installed" in native else {}),
            "runtime": {
                "tag": variant["release_tag"],
                "source_commit": variant["source_commit"],
                "package_bytes": variant["package_bytes"],
                "package_sha256": variant["package_sha256"],
                "binary_sha256": variant["server_binary_sha256"],
                "configuration_sha256": variant["configuration_sha256"],
                "model_sha256": native_model["artifact_sha256"],
                **({"build_profile": variant["build_profile"]} if "build_profile" in variant else {}),
                **({"configuration": native_configurations[native_variant],
                    "runtime_shape": variant["runtime_shape"]}
                   if native_configurations[native_variant] is not None else {}),
            },
            **({"probe_acceptance": public_probes(
                native["probe_acceptance"], native_configurations[native_variant], variant)}
               if native_configurations[native_variant] is not None else {}),
            "preparation": {**public_projection(native["preparation"], PREPARATION),
                            "capture_sha256": capture_digest(native["preparation"])},
            "observations": public_observations(native["observations"]),
            "documented_route": {"repository_path": route_rows[native_lane]["receipt"],
                                 "sha256": route_rows[native_lane]["sha256"]},
            "restoration": restoration_ref,
            "limitations": native["limitations"],
        })
        native_refs[f"{gpu_lane}_public_install"] = {
            "repository_path": relative(native_path), "sha256": staged_sha(native_path)}

    # 5. The documented-route acceptance.
    routes_doc: dict[str, Any] = {
        "artifact_type": "omp_ninfer_documented_route_acceptance",
        "schema_version": 1,
        "release": args.release,
        "as_of": args.as_of,
        "status": "passed",
        "operator_class": "owner-operated tester-equivalent",
        "mode": evidence["documented_routes"]["mode"],
        "document_sha256": executed_document,
        "current_document_sha256": current_document,
        "executed_blocks_match_current": True,
    }
    if current_document != executed_document:
        change = evidence["documented_routes"].get("document_change")
        require(isinstance(change, str) and bool(change),
                "the guide changed after the routes ran; evidence must describe document_change")
        routes_doc["document_change"] = change
    routes_doc.update({
        "candidate_commit": candidate,
        "routes": route_rows,
        "native_campaigns": native_campaigns,
        "steps": [{"lane": lane, "status": "passed"} for lane in lanes],
        "current_block_addresses": addresses,
        "restoration_receipt": restoration_ref,
        "deferred_routes": evidence["documented_routes"].get("deferred_routes", {}),
        "raw_prompts_outputs_or_secrets_included": False,
        "qualification_environment": evidence["documented_routes"]["qualification_environment"],
    })
    routes_path = acceptance_root / "documented-routes.json"
    stage(routes_path, routes_doc)

    # 6. The composed external-installation acceptance.
    composed = evidence["composed"]
    # Hash the promoted authority, not the draft snapshot that predates these receipts.
    authority["composition"]["status"] = composed["authority_status"]
    authority["composition"]["blockers"] = []
    stage(authority_path, authority)
    pending[release_root / "compatibility.json"] = pending[authority_path]
    compatibility_sha = staged_sha(authority_path)
    omp["compatibility_sha256"] = compatibility_sha
    client_components = release_root / "qualification" / "client-components.json"
    stage(client_components, {
        "artifact_type": "omp_ninfer_upstream_client_components",
        "schema_version": 1,
        "release": args.release,
        "omp": {key: value for key, value in omp.items()
                if key not in ("compatibility_authority", "compatibility_sha256")},
        "platforms": {OMP_PROFILE_PLATFORMS[profile["id"]]: profile["client_distribution"]
                      for profile in authority["profiles"]},
    })
    downloads = composed["public_client_downloads"]
    require(downloads.get("status") == "passed" and downloads.get("anonymous") is True,
            "public client downloads must pass without authentication")
    public_client_downloads = {
        "status": "passed", "anonymous": True, "assets": len(authority["profiles"]),
        "downloads": [{"profile": profile["id"],
                       "url": profile["client_distribution"]["asset_url"],
                       "sha256": profile["client_distribution"]["asset_sha256"]}
                      for profile in authority["profiles"]],
    }
    composed_path = acceptance_root / "composed-external-installation.json"
    steps = {lane: {**native_campaigns.get(lane, {"status": "passed"}),
                    "blocks": len(route_rows[lane]["steps"])} for lane in lanes}
    steps = {"public_client_downloads": public_client_downloads, **steps,
             "linux_live_client": {
                 **public_projection(composed["linux_live_client"], {
                     "status": STATUS, "omp_version": VERSION, "binary_sha256": HASH,
                     "profile": frozenset(("linux-docker-local",)), "fail_closed": FAIL_CLOSED}),
                 "capture_sha256": capture_digest(composed["linux_live_client"])}}
    stage(composed_path, {
        "artifact_type": "omp_ninfer_composed_external_installation",
        "schema_version": 1,
        "release": args.release,
        "as_of": args.as_of,
        "status": acceptance_status,
        **({"component_provenance": provenance} if provenance is not None else {}),
        "operator_class": "owner-operated tester-equivalent",
        "mode": composed["mode"],
        "client": {
            "distribution_kind": omp["distribution_kind"],
            "component_release_tag": omp["upstream_tag"],
            "upstream_repository": omp["upstream_repository"],
            "upstream_commit": omp["upstream_commit"],
            "upstream_tree": omp["upstream_tree"],
            "note": composed["client_note"],
        },
        "compatibility_authority": omp["compatibility_authority"],
        "compatibility_sha256": compatibility_sha,
        "windows_asset_sha256": omp["artifact_sha256"],
        "windows_binary_sha256": omp["binary_sha256"],
        "platform_receipts": platform_rows,
        "steps": steps,
        "tools": True,
        "vision": True,
        "vision_scope": composed["vision_scope"],
        "stateful_resume": True,
        "fail_closed": True,
        "runtime_incumbent_restored": True,
        "runtime_qualification": composed["runtime_qualification"],
        "evidence": {
            "documented_routes": {"repository_path": relative(routes_path),
                                  "sha256": staged_sha(routes_path)},
            **native_refs,
            "restoration": restoration_ref,
            "published_client_components": {"repository_path": relative(client_components),
                                            "sha256": staged_sha(client_components)},
        },
        "limitations": composed["limitations"] + waiver_limitations,
        "raw_prompts_outputs_or_secrets_included": False,
    })

    # 7. Ready posture: the authority, the qualification composition and the manifest.
    composition = qualification["composition"]
    composition["external_installation_acceptance"] = {
        "status": acceptance_status,
        "repository_path": relative(composed_path),
        "sha256": staged_sha(composed_path),
        "public_url": composition["external_installation_acceptance"].get("public_url"),
        "as_of": args.as_of,
        "release": args.release,
        "component_release_tag": omp["upstream_tag"],
        "tools": True,
        "vision": True,
        "stateful_resume": True,
        "fail_closed": True,
        "runtime_incumbent_restored": True,
        "windows_asset_sha256": omp["artifact_sha256"],
        "windows_binary_sha256": omp["binary_sha256"],
        "compatibility_authority": omp["compatibility_authority"],
        "compatibility_sha256": compatibility_sha,
        "platform_receipts": platform_rows,
        "note": " ".join([*([provenance["statement"]] if provenance is not None else []),
                          composed["qualification_note"], *waiver_limitations]),
    }
    routes_ref = {"repository_path": relative(routes_path), "sha256": staged_sha(routes_path)}
    composition["documented_route_acceptance"] = {"status": "passed", **routes_ref}
    # The summary the ready gate reads replaces the pending one staging wrote, restating this
    # composition instead of waiting for a hand edit.
    summary: dict[str, Any] = {
        "status": "passed",
        "scope": scope,
        "candidate_commit": candidate,
        # Every executed block still matches the guide (refused above otherwise), so committing
        # this evidence leaves the candidate's routes unchanged.
        "evidence_commit_changes_candidate": False,
        "evidence_path": routes_ref["repository_path"],
        "evidence_sha256": routes_ref["sha256"],
    }
    if "document_change" in routes_doc:
        summary["document_change"] = routes_doc["document_change"]
    summary.update({
        # check_route required every documented step to run and pass.
        "documented_route_steps": {lane: "{0}/{0}".format(len(route_rows[lane]["steps"]))
                                   for lane in lanes},
        "platform_receipts": platform_paths,
        "fresh_product_acceptance": True,
        "restoration": restoration_summary(restoration, lanes,
                                           restoration_ref["repository_path"], waived),
        "composition_run": True,
    })
    qualification["documented_route_acceptance"] = summary
    qualification["as_of"] = max(qualification["as_of"], args.as_of)
    qualification["external_installation_qualified"] = True
    qualification["remaining_release_gates"] = []
    # Component waivers are authored before a product candidate exists. This is the
    # first producer to record that candidate; bind only current, hash-verified waivers.
    from verify_release import validate_gate_waivers
    waiver_errors: list[str] = []
    staged_qualification = {**qualification, "documented_route_acceptance": {"status": "pending"}}
    validate_gate_waivers(ROOT, args.release, manifest, staged_qualification, waiver_errors)
    require(not waiver_errors, "; ".join(waiver_errors))
    parity_waivers = []
    for name, edge in qualification.get("observed_gates", {}).items():
        if re.fullmatch(r"rtx(?:5090|4090|3090)_(?:restore|sibling)_waiver", name) is None:
            continue
        path = ROOT / bound_file(ROOT, edge["repository_path"]).relative_to(ROOT.resolve())
        waiver = load(path)
        if waiver.get("artifact_type") != "omp_ninfer_founder_gate_waiver":
            continue
        require(waiver.get("candidate") in (None, candidate),
                f"{name}: waiver already binds a different candidate")
        waiver["candidate"] = candidate
        stage(path, waiver)
        parity_waivers.append(path)
    authored = [client_components, composed_path, routes_path, restoration_path,
                *(ROOT / path for path in platform_paths),
                *(ROOT / row["receipt"] for row in route_rows.values()),
                *(ROOT / row["repository_path"] for row in native_refs.values()), *parity_waivers]
    rebind_composed_evidence(qualification, {relative(path): staged_sha(path) for path in authored})
    stage(qualification_path, qualification)
    manifest["qualification"]["summary_sha256"] = staged_sha(qualification_path)
    manifest["status"] = "ready"
    manifest["publication"]["blockers"] = []
    manifest["publication"]["external_installation_qualified"] = True
    manifest["qualification"]["external_installation_passed"] = True
    stage(manifest_path, manifest)
    # No refusal checks, parsing, projection or serialization occur after this boundary.
    for path, data in pending.items():
        atomic_write(path, data)
    print(f"composed {args.release} acceptance: {len(lanes)} routes, {len(platform_rows)} client "
          f"receipts; commit, then rebind_release.py --pin <commit> --stage platform")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
