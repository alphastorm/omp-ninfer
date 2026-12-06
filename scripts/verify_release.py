#!/usr/bin/env python3
"""Validate the OMP NInfer release manifest and its bound profile/qualification.

components.model always binds RTX 5090 profiles, routes and qualification. Optional
components.native_model has the same pinned artifact shape and binds every native
variant; omit it when identical to model. Historical manifests without it retain
their shared model binding. Native variants must match the effective model hash,
and split-model compatibility rows must publish its URL, byte length and SHA-256.
Native quality-screen and fit bindings must match the receipts declared by the
qualification summary. Carried runtimes retain their predecessor's exact bindings,
including their cited bytes, without relabelling proofs as fresh admission.
Waivers bind only their recorded release/lane subjects and failures. Receipt
audits check staged hashes; stock-client descriptors must match all platform
binary identities, not mutable compatibility URL metadata.
From v0.18.0, ready acceptance re-derives the guide's current hash and block addresses,
reconciles every runner clone with the frozen review stage, and checks native observed
client/package records against that candidate's committed manifest. Older published
receipts retain their historical contract; public-text scanning covers every script.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Callable, Literal, NamedTuple
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from omp_client_environment import uses_per_model_stateful
import spec_cost_pins as pins
from release_profiles import (FAMILY_ARTIFACTS, LANE_TEMPLATE, QWEN4_BASE_CONTEXT,
                              QWEN4_LONG_CONTEXT_LOG_SCHEMA, QWEN4_MAX_CONTEXT, context_budget,
                              lane_runtime, stamp_profile, uses_qwen4_long_context)
from compose_native_qualification import (
    bidirectional_rollback,
    first_release_rollback,
    native_protocol_qualification_errors,
    native_build_profile,
    native_runtime_configuration,
    native_probe_acceptance_errors,
    matches_native_configuration,
    NATIVE_RECEIPT_POLICY_FIELDS,
)
from render_compatibility import (  # pyright: ignore[reportMissingImports]
    OMP_PROFILE_PLATFORMS,
    RUNTIME_COMPONENT_TAG_RES,
    UPSTREAM_OMP_REPOSITORY,
    load_authority,
    render as render_compatibility_matrix,
    runtime_variant_patterns,
    upstream_omp_asset_name,
    validate_client_distribution,
    validate_upstream_omp_identity,
)

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
GIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
OCI_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
OMP_RELEASE_ID_RE = re.compile(
    r"^(?P<version>[0-9]+\.[0-9]+\.[0-9]+)-cross-platform-"
    r"(?P<channel>preview|beta)-(?P<sequence>[1-9][0-9]*)$"
)
PRODUCT_RELEASE_RE = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?$")
GA_PRODUCT_RELEASE_RE = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")
OMP_ASSET_DOWNLOAD_RE = re.compile(
    r"^/alphastorm/homebrew-omp/releases/download/(?P<tag>[^/]+)/(?P<name>[^/]+)$"
)
PRIVATE_MARKERS = (
    "/Users/",
    "/home/",
    "C:\\Users\\",
    "nyc-pc",
    "sf-pc",
    "sf-old",
    "sf-nas",
    "ALPHA-DESKTOP",
    "ALPHA-NG",
    "ALPHA-OLD",
)
PLACEHOLDER_RE = re.compile(r"(?:<[^>]+>|\bTODO\b|\bTBD\b)", re.IGNORECASE)
RELEASE_TOKEN_RE = re.compile(r"__V[0-9]{4}_[A-Z0-9_]+__")
PENDING_RELEASE_PROSE_RE = re.compile(
    r"\b(?:unreleased|publication (?:pending|remains)|ready candidate)\b", re.IGNORECASE
)
# How releases describe unfinished release work: every staged manifest, compatibility authority
# and qualification since v0.6.9 says "pending", in any grammatical position ("acceptance is
# pending", "pins remain pending", "G4 is explicitly pending", "client acceptance pending",
# "Pending v0.13.1 candidate-bound acceptance"). A guard that listed phrasings let ready v0.11.0
# and v0.12.0 ship "the still-pending documented-route/composed acceptance" and "Fresh product
# acceptance is pending", so the state word itself is the marker.
PENDING_STATE_RE = re.compile(r"\bpending\b", re.IGNORECASE)
# Product vocabulary that reuses the word for engine or receipt state rather than release work:
# the server's pending-request queue and its timeout, and the hardware-pending qualification
# state the native package-build receipt records.
PENDING_PRODUCT_TERM_RE = re.compile(
    r"\bpending[\s-]+(?:timeouts?|requests?)\b|\brequests?\s+(?:is|are)\s+pending\b"
    r"|\bhardware-pending\b",
    re.IGNORECASE,
)
CLOSED_REVIEW_STATUS_RE = re.compile(r"^closed(?:-[a-z]+)*$")
NATIVE_ROUTE_LANES = {"rtx4090-native": "rtx4090-windows-native",
                      "rtx3090-native": "rtx3090-windows-native"}
NATIVE_WAIVER_NON_CLAIM = (
    "Native behavior completion, wrapper restoration audit and anonymous public-install acceptance are not claimed")
MARKDOWN_LINK_RE = re.compile(r'!?\[[^]]*\]\(([^)\s]+)(?:\s+["\'][^)]*["\'])?\)')
MARKDOWN_REFERENCE_RE = re.compile(r'^\[[^]]+\]:\s+(\S+)', re.MULTILINE)
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# A NInfer component tag and an OMP client component tag, as they appear in public prose.
COMPONENT_TAG_RE = re.compile(
    r"\bv\d+\.\d+\.\d+-qwen(?:38|4)-[0-9a-z-]+\.\d+\b"
    r"|\bomp-\d+\.\d+\.\d+-cross-platform-(?:preview|beta)-\d+\b"
)


class ContractError(Exception):
    pass


def load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ContractError(f"{path}: {error}") from error
    if not isinstance(value, dict):
        raise ContractError(f"{path}: root must be an object")
    return value


def validate_receipt_classes(root: Path, release_dir: Path, documents: list[dict],
                            errors: list[str]) -> None:
    """Reject rehearsals, including bound child receipts outside the release directory.

    Historical owner receipts predate receipt_class and remain valid. An owner-live
    label is not sufficient qualification: all existing identity/behavior gates still run.
    """
    seen: set[Path] = set()

    def visit(value: Any, label: str, directory: Path) -> None:
        if isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{label}[{index}]", directory)
        elif isinstance(value, dict):
            require(value.get("receipt_class") != "rehearsal",
                    f"{label}: rehearsal receipt is not qualification evidence", errors)
            for key, child in value.items():
                visit(child, f"{label}.{key}", directory)
        elif isinstance(value, str) and value.endswith(".json"):
            match = PRODUCT_RAW_URL_RE.fullmatch(value)
            reference = match.group(2) if match else value
            # Receipts also contain prose and complete shell commands ending in
            # ".json". Only path-shaped references are evidence edges, not those
            # command strings (which can exceed a filesystem component limit).
            if not re.fullmatch(r"[A-Za-z0-9_./-]+\.json", reference):
                return
            for candidate in (root / reference, directory / reference):
                path = candidate.resolve()
                if not path.is_relative_to(root.resolve()) or not path.is_file():
                    continue
                if path not in seen:
                    seen.add(path)
                    visit(load_json(path), path.relative_to(root.resolve()).as_posix(), path.parent)
                break

    for document in documents:
        visit(document, "bound evidence", release_dir)


def resolve_product_release(root: Path, requested: str | None) -> str:
    release = requested
    if release is None:
        release = load_json(root / "compatibility.json").get("product_release")
    if not isinstance(release, str) or PRODUCT_RELEASE_RE.fullmatch(release) is None:
        raise ContractError("product release must be a versioned release directory name")
    return release


def ga_release(release: Any) -> bool:
    return (
        isinstance(release, str)
        and GA_PRODUCT_RELEASE_RE.fullmatch(release) is not None
    )


def expected_omp_source_repository(release: str) -> str:
    return (
        "https://github.com/alphastorm/omp-monorepo"
        if release == "v0.1.0-beta.1"
        else "https://github.com/alphastorm/oh-my-pi"
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require(condition: bool, message: str, errors: list[str]) -> None:
    if not condition:
        errors.append(message)


def require_sha(value: Any, label: str, errors: list[str], *, nullable: bool = False) -> None:
    if nullable and value is None:
        return
    require(isinstance(value, str) and SHA256_RE.fullmatch(value) is not None,
            f"{label} must be a lower-case SHA-256", errors)


def require_git_sha(value: Any, label: str, errors: list[str], *, nullable: bool = False) -> None:
    if nullable and value is None:
        return
    require(isinstance(value, str) and GIT_SHA_RE.fullmatch(value) is not None,
            f"{label} must be a lower-case 40-character Git commit", errors)


def require_https(value: Any, label: str, errors: list[str], *, nullable: bool = False) -> None:
    if nullable and value is None:
        return
    require(isinstance(value, str) and urlparse(value).scheme == "https" and bool(urlparse(value).netloc),
            f"{label} must be an HTTPS URL", errors)


def effective_native_model(manifest: dict[str, Any]) -> dict[str, Any]:
    """Native variants bind native_model when present, otherwise the historical model.

    A malformed explicit override never falls back to the RTX 5090 model; component
    validation reports it, and native identity checks fail closed.
    """
    components = manifest.get("components", {})
    model = components.get("native_model", components.get("model", {}))
    return model if isinstance(model, dict) else {}


def validate_model_component(model: Any, label: str, errors: list[str], *, family: str = "qwen38") -> None:
    require(isinstance(model, dict), f"{label} must be an object", errors)
    if not isinstance(model, dict):
        return
    require_sha(model.get("artifact_sha256"), f"{label}.artifact_sha256", errors)
    require_https(model.get("repository"), f"{label}.repository", errors)
    require_git_sha(model.get("revision"), f"{label}.revision", errors)
    require_https(model.get("artifact_url"), f"{label}.artifact_url", errors)
    require(family in FAMILY_ARTIFACTS and model.get("artifact_name") == FAMILY_ARTIFACTS[family],
            f"{label}.artifact_name must be {FAMILY_ARTIFACTS.get(family, 'a supported model')}", errors)
    expected_url = (
        f"{model.get('repository')}/resolve/{model.get('revision')}/{model.get('artifact_name')}"
    )
    require(model.get("artifact_url") == expected_url,
            f"{label}.artifact_url must bind repository, revision, and name", errors)
    require(type(model.get("artifact_bytes")) is int and model["artifact_bytes"] > 0,
            f"{label}.artifact_bytes must be a positive integer", errors)


def validate_upstream_omp_component(omp: dict[str, Any], errors: list[str]) -> None:
    label = "components.omp"
    try:
        validate_upstream_omp_identity(omp, label)
    except ValueError as error:
        errors.append(str(error))
    require_git_sha(omp.get("upstream_tree"), f"{label}.upstream_tree", errors)
    tag = omp.get("upstream_tag")
    require(isinstance(tag, str) and omp.get("distribution_version") == tag.removeprefix("v"),
            f"{label}.distribution_version must equal upstream_tag without its v prefix", errors)
    platform = omp.get("platform")
    require(isinstance(platform, str) and platform in OMP_PROFILE_PLATFORMS.values(),
            f"{label}.platform must name a supported upstream platform", errors)
    require(isinstance(platform, str)
            and omp.get("artifact_name") == upstream_omp_asset_name(platform),
            f"{label}.artifact_name must match the platform's upstream binary", errors)
    for key in ("release_id", "artifact_release_id", "artifact_asset_id", "artifact_bytes"):
        require(type(omp.get(key)) is int and omp[key] > 0,
                f"{label}.{key} must be a positive integer", errors)
    require(omp.get("release_id") == omp.get("artifact_release_id"),
            f"{label}.artifact_release_id must equal release_id", errors)
    require(omp.get("artifact_published") is True, f"{label}.artifact_published must be true", errors)
    for key in ("artifact_sha256", "binary_sha256"):
        require_sha(omp.get(key), f"{label}.{key}", errors)
    require(omp.get("binary_sha256") == omp.get("artifact_sha256"),
            f"{label}.binary_sha256 must equal artifact_sha256 for an upstream raw binary", errors)
    require(omp.get("artifact_url") == (
        f"{UPSTREAM_OMP_REPOSITORY}/releases/download/{tag}/{omp.get('artifact_name')}"
    ), f"{label}.artifact_url must bind the upstream tag and artifact name", errors)


def validate_upstream_client_bindings(
    omp: dict[str, Any], profiles: list[dict[str, Any]], errors: list[str]
) -> None:
    matched = False
    for profile in profiles:
        profile_id = profile.get("id")
        platform = OMP_PROFILE_PLATFORMS.get(profile_id)
        label = f"compatibility {profile_id} client_distribution"
        client = profile.get("client_distribution", {})
        require(client.get("distribution_kind") == "upstream-release",
                f"{label}.distribution_kind must match the upstream-release manifest", errors)
        if platform is not None:
            try:
                validate_client_distribution(client, label, platform)
            except ValueError as error:
                errors.append(str(error))
        for key in ("upstream_repository", "upstream_tag", "upstream_commit", "release_id"):
            require(client.get(key) == omp.get(key),
                    f"{label}.{key} must match components.omp.{key}", errors)
        if platform != omp.get("platform"):
            continue
        matched = True
        for key, component_key in (
            ("asset_name", "artifact_name"), ("asset_url", "artifact_url"),
            ("asset_id", "artifact_asset_id"), ("asset_bytes", "artifact_bytes"),
            ("asset_sha256", "artifact_sha256"), ("binary_sha256", "binary_sha256"),
        ):
            require(client.get(key) == omp.get(component_key),
                    f"{label}.{key} must match components.omp.{component_key}", errors)
    require(matched, "components.omp.platform must have a matching compatibility client row", errors)


def validate_client_components(root: Path, release: str, omp: dict[str, Any],
                               compatibility: dict[str, Any], errors: list[str]) -> None:
    """Validate stock descriptors without comparing mutable pin-dance URLs.

    Pre-stock fork descriptors describe archives rather than raw binaries and
    retain their historical format.
    """
    if omp.get("distribution_kind") != "upstream-release":
        return
    label = "qualification/client-components.json"
    path = root / "releases" / release / label
    if not path.is_file():
        errors.append(f"{label} must exist for an upstream-release client")
        return
    descriptor = load_json(path)
    require(descriptor.get("artifact_type") == "omp_ninfer_upstream_client_components"
            and descriptor.get("schema_version") == 1,
            f"{label} must be a schema-1 upstream client descriptor", errors)
    require(descriptor.get("release") == release,
            f"{label}.release must match the manifest", errors)
    primary, platforms = descriptor.get("omp"), descriptor.get("platforms")
    require(isinstance(primary, dict), f"{label}.omp must be an object", errors)
    require(isinstance(platforms, dict) and set(platforms) == set(OMP_PROFILE_PLATFORMS.values()),
            f"{label}.platforms must contain darwin-arm64, windows-x64 and linux-x64", errors)
    if not isinstance(primary, dict) or not isinstance(platforms, dict):
        return
    descriptor_errors: list[str] = []
    validate_upstream_omp_component(primary, descriptor_errors)
    for field in (
        "distribution_kind", "upstream_repository", "upstream_tag", "upstream_commit",
        "upstream_tree", "release_id", "distribution_version", "platform", "artifact_name",
        "artifact_url", "artifact_release_id", "artifact_asset_id", "artifact_published",
        "artifact_bytes", "artifact_sha256", "binary_sha256",
    ):
        require(primary.get(field) == omp.get(field),
                f"{label}.omp.{field} must match components.omp.{field}", errors)
    rows = []
    authority_rows = {row["id"]: row.get("client_distribution", {})
                      for row in compatibility.get("profiles", []) if isinstance(row, dict) and "id" in row}
    for profile_id, platform in OMP_PROFILE_PLATFORMS.items():
        client = platforms.get(platform)
        require(isinstance(client, dict), f"{label}.platforms.{platform} must be an object", errors)
        if not isinstance(client, dict):
            continue
        rows.append({"id": profile_id, "client_distribution": client})
        authority = authority_rows.get(profile_id, {})
        for field in (
            "distribution_kind", "upstream_repository", "upstream_tag", "upstream_commit",
            "architecture", "published", "release_id", "asset_id", "asset_name", "asset_url",
            "asset_bytes", "asset_sha256", "binary_sha256",
        ):
            require(client.get(field) == authority.get(field),
                    f"{label}.platforms.{platform}.{field} must match compatibility {profile_id}", errors)
    validate_upstream_client_bindings(primary, rows, descriptor_errors)
    errors.extend(f"{label}: {error}" for error in descriptor_errors)


def validate_receipt_audit(root: Path, release: str, errors: list[str],
                           pin: pins.ReleasePin | None = None) -> None:
    """Check retained staged bytes, not superseded stage/composition digests.

    v0.13.x audits recorded pre-replacement snapshots even for replaced files.
    From v0.14.0 staged_sha256 means retained bytes; dropped rows and rows without
    a staged hash make no retained-byte claim. v0.16.2 expanded qualification-
    relative names to release-relative names.
    """
    version = product_version(release) or (0, 0, 0)
    if version < (0, 14, 0):
        return
    release_dir = root / "releases" / release
    path = release_dir / "qualification/receipt-audit.json"
    if not path.is_file():
        return
    label = "qualification/receipt-audit.json"
    audit = load_json(path)
    require(audit.get("artifact_type") == "omp_ninfer_release_receipt_audit"
            and audit.get("schema_version") == 1,
            f"{label} must be a schema-1 receipt audit", errors)
    require(audit.get("release") == release, f"{label}.release must match the manifest", errors)
    rows = audit.get("files")
    if not isinstance(rows, list):
        errors.append(f"{label}.files must be an array")
        return
    directory = release_dir if version >= (0, 16, 2) else path.parent
    seen = set()
    pin_assets = ({root.resolve() / pin.binding["table"]["path"]: pin.digest,
                   root.resolve() / pin.binding["capture"]["repository_path"]: pin.binding["capture"]["sha256"]}
                  if pin else {})
    for index, row in enumerate(rows):
        row_label = f"{label}.files[{index}]"
        if not isinstance(row, dict):
            errors.append(f"{row_label} must be an object")
            continue
        name = row.get("file")
        target = (directory / name).resolve() if isinstance(name, str) else directory.resolve()
        valid = (isinstance(name, str) and bool(name) and not Path(name).is_absolute()
                 and target.is_relative_to(directory.resolve()) and target != directory.resolve())
        require(valid, f"{row_label}.file must stay inside its audited directory", errors)
        if not valid:
            continue
        require(target not in seen, f"{row_label}.file must not be duplicated", errors)
        seen.add(target)
        if target in pin_assets:
            require(row.get("disposition") != "dropped" and row.get("staged_sha256") == pin_assets.pop(target),
                    f"{row_label} must bind the admitted spec cost asset", errors)
            continue  # The pin checker already verified the bytes (or classified local table drift).
        if row.get("disposition") == "dropped" or "staged_sha256" not in row:
            continue
        require_sha(row["staged_sha256"], f"{row_label}.staged_sha256", errors)
        require(target.is_file(), f"{row_label}.staged_sha256 requires an existing staged file", errors)
        if target.is_file():
            require(sha256_file(target) == row["staged_sha256"],
                    f"{row_label}.staged_sha256 must match staged file bytes ({name})", errors)
    require(not pin_assets, f"{label} must inventory both spec cost assets", errors)


def client_identity_pins(omp: dict[str, Any], compatibility: dict[str, Any]) -> set[str]:
    pins = {omp.get(key) for key in (
        "upstream_tag", "upstream_commit", "source_commit", "component_release_tag",
        "distribution_version", "artifact_url",
    )}
    tag = omp.get("upstream_tag")
    if isinstance(tag, str):
        pins.add(tag.removeprefix("v"))
    for profile in compatibility["profiles"]:
        client = profile["client_distribution"]
        pins.update(client.get(key) for key in ("source_commit", "release_tag", "asset_url"))
    return {pin for pin in pins if isinstance(pin, str) and pin}


def client_pin_locations(directory: Path, client_pins: set[str]) -> list[str]:
    locations = []
    encoded = [(pin, pin.encode("utf-8")) for pin in sorted(client_pins)]
    for path in sorted(directory.rglob("*")):
        # The v4 input has a closed, independently validated schema with no client references.
        if not path.is_file() or path.relative_to(directory).as_posix() == pins.TABLE_ASSET:
            continue
        relative = path.relative_to(directory)
        for pin, _ in encoded:
            if pin in str(relative):
                locations.append(f"{relative}:1: filename retains predecessor OMP identity {pin!r}")
        for line_number, line in enumerate(path.read_bytes().splitlines(), 1):
            for pin, needle in encoded:
                if needle in line:
                    locations.append(
                        f"{relative}:{line_number}: retains predecessor OMP identity {pin!r}"
                    )
    return locations


def historical_fork_client_pins(root: Path, release: str) -> set[str]:
    """Immutable fork manifests remain the authority for client identities we retired."""
    pins = set()
    for path in sorted((root / "releases").glob("*/manifest.json")):
        if path.parent.name == release:
            continue
        omp = load_json(path).get("components", {}).get("omp", {})
        if "distribution_kind" in omp:
            continue
        authority = path.parent / "compatibility.json"
        pins.update(omp.get(key) for key in ("component_release_tag", "source_commit", "artifact_url"))
        for profile in load_json(authority)["profiles"]:
            client = profile["client_distribution"]
            pins.update(client.get(key) for key in ("release_tag", "source_commit", "asset_url"))
    # Version-only historical prose is not an artifact pin; exact fork identities are.
    return {pin for pin in pins if isinstance(pin, str) and pin}


def require_product_raw_url(value: Any, label: str, path: str, errors: list[str]) -> None:
    require_https(value, label, errors)
    require(
        isinstance(value, str)
        and re.fullmatch(
            r"https://raw\.githubusercontent\.com/alphastorm/omp-ninfer/"
            r"[0-9a-f]{40}/" + re.escape(path),
            value,
        )
        is not None,
        f"{label} must bind an immutable product commit and path",
        errors,
    )


PRODUCT_RAW_URL_RE = re.compile(
    r"https://raw\.githubusercontent\.com/alphastorm/omp-ninfer/([0-9a-f]{40})/(.+)"
)


def pinned_blob_sha256(
    root: Path, commit: str, path: str, cache: dict[tuple[str, str], str | None]
) -> str | None:
    """SHA-256 of ``path`` at ``commit`` in the repository at ``root``.

    None when the commit is not in local history (shallow clones, exported trees); the
    string "absent" when the commit is known but does not contain the path.
    """
    key = (commit, path)
    if key not in cache:
        result: str | None = None
        if (root / ".git").exists():
            probe = subprocess.run(
                ["git", "-C", str(root), "cat-file", "-e", f"{commit}^{{commit}}"],
                capture_output=True,
            )
            if probe.returncode == 0:
                shown = subprocess.run(
                    ["git", "-C", str(root), "show", f"{commit}:{path}"],
                    capture_output=True,
                )
                result = (
                    hashlib.sha256(shown.stdout).hexdigest()
                    if shown.returncode == 0
                    else "absent"
                )
        cache[key] = result
    return cache[key]


def require_pinned_bytes(
    root: Path,
    url: Any,
    expected_sha256: Any,
    label: str,
    errors: list[str],
    cache: dict[tuple[str, str], str | None],
) -> None:
    """A pinned raw URL must serve exactly the bytes its companion SHA-256 records.

    Fails closed: a commit that local history cannot resolve is an error, not a skip, because
    the check is requested explicitly and a vacuous pass would read as verified.
    """
    match = PRODUCT_RAW_URL_RE.fullmatch(url) if isinstance(url, str) else None
    if match is None or not isinstance(expected_sha256, str):
        return
    commit, path = match.group(1), match.group(2)
    observed = pinned_blob_sha256(root, commit, path, cache)
    require(observed is not None,
            f"{label} pins commit {commit[:12]} which is not in local git history "
            "(full history is required to verify pins)", errors)
    require(observed != "absent",
            f"{label} pins commit {commit[:12]} which does not contain {path}", errors)
    require(observed in (None, "absent") or observed == expected_sha256,
            f"{label} pins commit {commit[:12]} whose {path} differs from the recorded SHA-256",
            errors)


def pinned_evidence(
    manifest: dict[str, Any],
    compatibility: dict[str, Any],
    qualification: dict[str, Any],
) -> Iterator[tuple[str, Any, Any]]:
    """Every (label, url, sha256) evidence pin a ready release publishes."""
    manifest_qualification = manifest.get("qualification", {})
    yield ("qualification.public_url", manifest_qualification.get("public_url"),
           manifest_qualification.get("summary_sha256"))
    omp = manifest.get("components", {}).get("omp", {})
    yield ("components.omp.compatibility_url", omp.get("compatibility_url"),
           omp.get("compatibility_sha256"))
    for item in manifest.get("components", {}).get("ninfer_variants", []):
        if isinstance(item, dict):
            qual = item.get("qualification", {})
            yield (f"components.ninfer_variants[{item.get('id')}].qualification.public_url",
                   qual.get("public_url"), qual.get("sha256"))
    acceptance = qualification.get("composition", {}).get("external_installation_acceptance", {})
    yield ("external acceptance public_url", acceptance.get("public_url"), acceptance.get("sha256"))
    for profile_item in compatibility.get("profiles", []):
        if not isinstance(profile_item, dict):
            continue
        profile_id = profile_item.get("id")
        receipt = profile_item.get("gpu_qualification", {}).get("receipt", {})
        yield (f"compatibility {profile_id} gpu_qualification.receipt.url",
               receipt.get("url"), receipt.get("sha256"))
        acceptance_receipt = profile_item.get("acceptance_receipt", {})
        if isinstance(acceptance_receipt, dict):
            yield (f"compatibility {profile_id} acceptance_receipt.url",
                   acceptance_receipt.get("url"), acceptance_receipt.get("sha256"))
    for item in compatibility.get("runtime_variants", []):
        if isinstance(item, dict):
            receipt = item.get("qualification_receipt", {})
            yield (f"compatibility.runtime_variants[{item.get('id')}].qualification_receipt.url",
                   receipt.get("url"), receipt.get("sha256"))


def validate_pinned_evidence(
    root: Path,
    manifest: dict[str, Any],
    compatibility: dict[str, Any],
    qualification: dict[str, Any],
    errors: list[str],
    *,
    lane_only: bool = False,
) -> None:
    cache: dict[tuple[str, str], str | None] = {}
    ancestors: dict[str, bool] = {}
    for label, url, expected in pinned_evidence(manifest, compatibility, qualification):
        if lane_only and not (
            label.startswith("compatibility ")
            and label.endswith("gpu_qualification.receipt.url")
            or label.startswith("compatibility.runtime_variants[")
            and label.endswith("qualification_receipt.url")
        ):
            continue
        require_pinned_bytes(root, url, expected, label, errors, cache)
        match = PRODUCT_RAW_URL_RE.fullmatch(url) if isinstance(url, str) else None
        if match is not None:
            commit = match.group(1)
            if commit not in ancestors:
                ancestors[commit] = subprocess.run(
                    ["git", "-C", str(root), "merge-base", "--is-ancestor", commit, "HEAD"],
                    capture_output=True,
                ).returncode == 0
            require(ancestors[commit],
                    f"{label} pins commit {commit[:12]} which is not an ancestor of HEAD", errors)


def validate_rtx5090_receipt_identity(manifest: dict[str, Any], receipt: dict[str, Any],
                                      errors: list[str]) -> None:
    components, runtime = manifest["components"], manifest["runtime_identity"]
    ninfer, model = components["ninfer"], components["model"]
    identity = receipt.get("identity")
    pin = manifest.get("spec_cost_table")
    gates = receipt.get("gates")
    protocol = gates.get("agent_protocol") if isinstance(gates, dict) else None
    protocol = protocol if isinstance(protocol, dict) else {}
    if isinstance(pin, dict):
        try:
            digest = pin["table"]["sha256"]
            pins.require_observation(receipt, digest, "primary RTX 5090 qualification start")
            pins.require_observation(protocol, digest, "primary RTX 5090 qualification restart")
            require(receipt.get("status") == "passed" and isinstance(identity, dict)
                    and "config_sha256" in identity
                    and protocol.get("status") == "passed" and protocol.get("no_resurrection") is True
                    and receipt.get("hardware_id_sha256") == pin["hardware_id_sha256"],
                    "pinned RTX 5090 qualification and restart must pass on the bound hardware", errors)
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            errors.append(str(error))
    else:
        require("spec_cost_table" not in receipt and "spec_cost_table" not in protocol,
                "primary RTX 5090 receipt requests an undeclared pin", errors)
    long_context = uses_qwen4_long_context(runtime)
    if long_context:
        from qualify_rtx5090_profile import near_ceiling_prompt_band

        require(receipt.get("status") == "passed" and isinstance(identity, dict)
                and "config_sha256" in identity,
                "long-context RTX 5090 requires a passing configuration-bound qualification receipt", errors)
        schema = receipt.get("request_log_schema_version")
        require(type(schema) is int and schema == QWEN4_LONG_CONTEXT_LOG_SCHEMA,
                f"long-context RTX 5090 qualification must observe request log schema {QWEN4_LONG_CONTEXT_LOG_SCHEMA}",
                errors)
        lower, upper = near_ceiling_prompt_band(runtime["maximum_context_tokens"])
        gates = receipt.get("gates")
        prefill = gates.get("prefill_curve") if isinstance(gates, dict) else None
        prompt = prefill.get("prompt_tokens") if isinstance(prefill, dict) and prefill.get("status") == "passed" else None
        require(type(prompt) is int and lower <= prompt <= upper,
                f"long-context RTX 5090 qualification requires {lower}..{upper} measured prompt tokens "
                "in a passing prefill_curve gate", errors)
    # Receipts before v0.7.2 predate the recorded configuration identity.
    if not isinstance(identity, dict) or "config_sha256" not in identity:
        return
    fields = (
        ("deployment_profile", runtime.get("deployment_profile"), "runtime_identity.deployment_profile"),
        ("config_sha256", runtime.get("configuration_sha256"), "runtime_identity.configuration_sha256"),
        ("binary_sha256", ninfer.get("server_binary_sha256"), "components.ninfer.server_binary_sha256"),
        ("model_artifact_sha256", model.get("artifact_sha256"), "components.model.artifact_sha256"),
    )
    if long_context or isinstance(pin, dict):
        fields += (
            ("patch_stack_sha", ninfer.get("source_commit"), "components.ninfer.source_commit"),
            ("upstream_base_sha", ninfer.get("upstream_commit"), "components.ninfer.upstream_commit"),
            ("model_id", runtime.get("public_model_id"), "runtime_identity.public_model_id"),
        )
    for key, expected, source in fields:
        require(identity.get(key) == expected,
                f"primary RTX 5090 qualification receipt identity.{key} must equal {source}", errors)


def validate_launch_identity(
    manifest: dict[str, Any],
    profiles: list[tuple[str, dict[str, Any]]],
    receipt_path: Path,
    errors: list[str],
) -> None:
    """An installable GA release must launch, and have qualified, the identity it declares.

    The documented launcher refuses a profile whose configuration does not hash to the
    manifest's identity: v0.8.3 was staged under a new deployment profile name with v0.8.2's
    identity, which hashes the old name, and its route was refused inside a production window.
    The RTX 5090 lane receipt records the identity its qualified server reported, so a release
    declaring another configuration claims a qualification it does not have.
    """
    components = manifest.get("components", {})
    ninfer = components.get("ninfer", {})
    model = components.get("model", {})
    runtime = manifest.get("runtime_identity", {})

    for label, profile in profiles:
        arguments = profile.get("server", {}).get("arguments", [])
        if not isinstance(arguments, list):
            continue
        for flag, expected, source in (
            ("--binary-sha256", ninfer.get("server_binary_sha256"),
             "components.ninfer.server_binary_sha256"),
            ("--artifact-sha256", model.get("artifact_sha256"),
             "components.model.artifact_sha256"),
            ("--config-sha256", runtime.get("configuration_sha256"),
             "runtime_identity.configuration_sha256"),
        ):
            require(arguments.count(flag) == 1 and argument_value(arguments, flag) == expected,
                    f"{label}: {flag} must occur once and equal {source}", errors)
        # The identity a server echoes must be the identity of the configuration the launcher
        # actually runs: a declared value copied from a qualification of a different
        # configuration is a false public claim (measured on v0.6.2, whose route declared the
        # checkpointed identity while running with no checkpoint store).
        require(runtime.get("configuration_sha256") == configuration_identity(profile),
                f"{label}: runtime_identity.configuration_sha256 must equal the identity of the "
                "configuration this profile launches", errors)

    validate_rtx5090_receipt_identity(manifest, load_json(receipt_path) if receipt_path.is_file() else {}, errors)


def validate_native_receipt_bindings(
    manifest: dict[str, Any], qualification: dict[str, Any], errors: list[str],
) -> None:
    """Declared native screen/fit gates must bind the same receipts in the manifest."""
    gates = qualification.get("observed_gates", {})
    if not isinstance(gates, dict):
        return
    for variant in manifest.get("components", {}).get("ninfer_variants", []):
        if not isinstance(variant, dict) or variant.get("id") not in NINFER_VARIANT_IDS:
            continue
        lane = variant["id"].split("-")[0]
        bindings = variant.get("qualification", {})
        for field in ("quality_screen", "identity_proof", "fit"):
            gate_name = f"{lane}_{field}"
            reference = gates.get(gate_name)
            # Historical releases need not invent gates they never declared.
            if not isinstance(reference, dict) or "repository_path" not in reference:
                continue
            require(isinstance(bindings, dict) and bindings.get(field) == {
                "path": reference["repository_path"], "sha256": reference.get("sha256")},
                f"{variant['id']}.qualification.{field} must match "
                f"qualification.observed_gates.{gate_name}", errors)


def validate_ga_evidence_bindings(
    release: Any,
    manifest: dict[str, Any],
    compatibility: dict[str, Any],
    qualification: dict[str, Any],
    errors: list[str],
    *,
    pinned: bool = True,
) -> None:
    """A ready GA release's derived records must name the manifest's exact components.

    The qualification summary's runtime identity and the native variant rows of the
    compatibility authority and qualification composition are all copies of manifest
    identities; a copy that drifts is a stale public claim.
    """
    components = manifest.get("components", {})
    ninfer = components.get("ninfer", {})
    runtime = manifest.get("runtime_identity", {})

    identity = qualification.get("runtime_identity", {})
    composition = qualification.get("composition", {})
    behavioral = composition.get("behavioral_qualification", {})
    for key, expected, source in (
        ("upstream_commit", ninfer.get("upstream_commit"), "components.ninfer.upstream_commit"),
        ("release_source_archive_sha256", ninfer.get("source_archive_sha256"),
         "components.ninfer.source_archive_sha256"),
        ("behavioral_source_commit", behavioral.get("source_commit"),
         "composition.behavioral_qualification.source_commit"),
    ):
        require(identity.get(key) == expected,
                f"qualification.runtime_identity.{key} must equal {source}", errors)

    manifest_variants = {
        item.get("id"): item
        for item in components.get("ninfer_variants", [])
        if isinstance(item, dict)
    }
    for item in compatibility.get("runtime_variants", []):
        if not isinstance(item, dict):
            continue
        source_item = manifest_variants.get(item.get("id"))
        if source_item is None:
            continue
        prefix = f"compatibility.runtime_variants[{item.get('id')}]"
        for key in ("release_tag", "source_commit", "package_name", "package_url",
                    "package_sha256", "package_bytes", "maximum_context_tokens", "build_profile"):
            require(item.get(key) == source_item.get(key),
                    f"{prefix}.{key} must equal the manifest component", errors)
        receipt = item.get("qualification_receipt", {})
        qual = source_item.get("qualification", {})
        require(receipt.get("path") == qual.get("summary"),
                f"{prefix}.qualification_receipt.path must equal the manifest qualification summary",
                errors)
        require(receipt.get("sha256") == qual.get("sha256"),
                f"{prefix}.qualification_receipt.sha256 must equal the manifest qualification hash",
                errors)
        if pinned and isinstance(qual.get("summary"), str):
            require_product_raw_url(receipt.get("url"),
                                    f"{prefix}.qualification_receipt.url", qual["summary"], errors)

    native = composition.get("native_runtime_variants", {})
    for variant_id, entry in (native.items() if isinstance(native, dict) else ()):
        source_item = manifest_variants.get(variant_id)
        if source_item is None or not isinstance(entry, dict):
            continue
        prefix = f"qualification.composition.native_runtime_variants[{variant_id}]"
        qual = source_item.get("qualification", {})
        for key, expected in (
            ("release_tag", source_item.get("release_tag")),
            ("package_sha256", source_item.get("package_sha256")),
            ("build_profile", source_item.get("build_profile")),
            ("repository_path", qual.get("summary")),
            ("sha256", qual.get("sha256")),
        ):
            require(entry.get(key) == expected,
                    f"{prefix}.{key} must equal the manifest component", errors)

    for profile_item in compatibility.get("profiles", []):
        if not isinstance(profile_item, dict):
            continue
        profile_id = profile_item.get("id")
        gpu = profile_item.get("gpu_qualification", {})
        require(gpu.get("profile") == runtime.get("deployment_profile"),
                f"compatibility {profile_id} gpu_qualification.profile must equal the manifest deployment profile",
                errors)
        if pinned:
            require_product_raw_url(gpu.get("receipt", {}).get("url"),
                                    f"compatibility {profile_id} gpu_qualification.receipt.url",
                                    f"releases/{release}/qualification/rtx5090.json", errors)


def walk_string_fields(value: Any, path: str) -> Iterator[tuple[str, str]]:
    """Every string in a JSON document, with its path."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for field, child in value.items():
            yield from walk_string_fields(child, f"{path}.{field}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from walk_string_fields(child, f"{path}[{index}]")


def walk_strings(value: Any) -> list[str]:
    return [text for _, text in walk_string_fields(value, "")]


def pending_release_state(text: str) -> list[re.Match[str]]:
    """Where prose still describes release work as unfinished, outside the product terms."""
    masked = PENDING_PRODUCT_TERM_RE.sub(lambda term: " " * len(term.group(0)), text)
    return list(PENDING_STATE_RE.finditer(masked))


def walk_object_fields(
    value: Any, path: str
) -> Iterator[tuple[str, str, Any]]:
    if isinstance(value, dict):
        for field, child in value.items():
            child_path = f"{path}.{field}"
            yield child_path, field, child
            yield from walk_object_fields(child, child_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from walk_object_fields(child, f"{path}[{index}]")


# Fields the acceptance phase writes: the composer's results and the review ledger's closure.
COMPOSER_OWNED = tuple(re.compile(pattern + r"(?:$|[.\[])") for pattern in (
    r"manifest\.status",
    r"manifest\.publication\.(?:blockers|external_installation_qualified)",
    r"manifest\.qualification\.external_installation_passed",
    r"qualification\.(?:documented_route_acceptance|remaining_release_gates|as_of|external_installation_qualified)",
    r"qualification\.composition\.(?:external_installation_acceptance|documented_route_acceptance|review)",
    r"compatibility\.composition\.(?:status|blockers)",
    r"compatibility\.profiles\[\d+\]\.(?:status|installable|blockers|acceptance_receipt)",
))


def validate_ready_state_consistency(
    manifest: dict[str, Any],
    compatibility: dict[str, Any],
    qualification: dict[str, Any],
    errors: list[str],
    *,
    exclude: tuple[re.Pattern[str], ...] = (),
) -> None:
    forbidden_markers = ("draft", "pending")
    stale_phrases = (
        "release draft",
        "remains blocked",
        "remain blocked",
        "in qualification",
    )
    for label, document in (
        ("manifest", manifest),
        ("compatibility", compatibility),
        ("qualification", qualification),
    ):
        for path, field, value in walk_object_fields(document, label):
            if any(pattern.match(path) for pattern in exclude):
                continue
            if field == "status" and isinstance(value, str):
                normalized = value.casefold()
                require(
                    not any(marker in normalized for marker in forbidden_markers),
                    f"{path} must not contain draft or pending in ready mode",
                    errors,
                )
            if field == "authority_id" and isinstance(value, str):
                normalized = value.casefold()
                require(
                    not any(
                        marker in normalized
                        for marker in forbidden_markers
                    ),
                    f"{path} must not contain draft or pending in ready mode",
                    errors,
                )
            if field in {"remaining_release_gates"}:
                require(
                    isinstance(value, list) and value == [],
                    f"{path} must be an empty array in ready mode",
                    errors,
                )
            if label in {"manifest", "compatibility"} and field == "blockers":
                require(
                    isinstance(value, list) and value == [],
                    f"{path} must be an empty array in ready mode",
                    errors,
                )
        for path, text in walk_string_fields(document, label):
            if any(pattern.match(path) for pattern in exclude):
                continue
            normalized = text.casefold()
            stale = [phrase for phrase in stale_phrases if phrase in normalized]
            stale += [match.group(0) for match in pending_release_state(text)]
            errors.extend(f"{path} contains stale release-state phrase {phrase!r} in ready mode"
                          for phrase in stale)


def bound_file(root: Path, reference: Any) -> Path | None:
    """The checked-in file a repository-relative evidence reference names, if it exists."""
    if not isinstance(reference, str):
        return None
    path = (root / reference).resolve()
    return path if path.is_relative_to(root.resolve()) and path.is_file() else None


def validate_repository_bindings(root: Path, value: Any, errors: list[str],
                                 label: str = "qualification", *, require_hashes: bool = True) -> None:
    """Enforce every repository file/hash binding, including nested qualification entries."""
    if isinstance(value, list):
        for index, child in enumerate(value):
            validate_repository_bindings(root, child, errors, f"{label}[{index}]",
                                         require_hashes=require_hashes)
    elif isinstance(value, dict):
        if "repository_path" in value and (require_hashes or "sha256" in value):
            reference = value["repository_path"]
            path = bound_file(root, reference)
            valid_path = (isinstance(reference, str) and not Path(reference).is_absolute()
                          and path is not None)
            require(valid_path, f"{label}.repository_path must name a file inside the repository", errors)
            require_sha(value.get("sha256"), f"{label}.sha256", errors)
            if valid_path:
                require(sha256_file(path) == value.get("sha256"),
                        f"{label}.sha256 must match repository file bytes", errors)
        for key, child in value.items():
            validate_repository_bindings(root, child, errors, f"{label}.{key}",
                                         require_hashes=require_hashes)


def validate_waived_position(row: Any, probe: str, label: str, errors: list[str]) -> None:
    """Check the named parity rule, position numbering and measured arithmetic."""
    if not isinstance(row, dict):
        errors.append(f"{label} waived position must be an object")
        return
    job = row.get("job")
    require(isinstance(job, str) and re.fullmatch(rf"{probe}(-run-\d+)?", job) is not None,
            f"{label} job must name the {probe} probe or a numbered run", errors)
    position = row.get("position")
    require(type(position) is int and (
        (probe == "restore" and position in (3, 4) and row.get("label") == f"restore_{position - 3}")
        or (probe == "sibling" and position == 1 and row.get("label") == "base")),
        f"{label} position and label must match the {probe} probe", errors)
    require(row.get("probe") == ("two-restart restore" if probe == "restore" else "sibling"),
            f"{label} probe must match the observed gate", errors)
    incumbent, candidate = row.get("incumbent_ttft_s"), row.get("candidate_ttft_s")
    numeric = all(type(value) in (int, float) and math.isfinite(value) and value > 0
                  for value in (incumbent, candidate))
    require(numeric, f"{label} TTFT measurements must be finite positive numbers", errors)
    if not numeric:
        return
    bound = incumbent + max(0.25, 0.25 * incumbent)
    for field, expected in (("bound_s", bound), ("excess_s", candidate - bound)):
        if field in row:
            require(type(row[field]) in (int, float)
                    and math.isclose(row[field], expected, rel_tol=0, abs_tol=1e-9),
                    f"{label} {field} must match measured TTFT arithmetic", errors)
    rule = row.get("rule")
    if rule == "p16-agent-parity/2 candidate TTFT <= incumbent + max(0.25 s, 25%)":
        require(candidate > bound, f"{label} must retain the failed TTFT measurement", errors)
    elif rule == "p16-agent-parity/2 candidate cached-minus-prompt >= incumbent":
        gaps = {}
        for arm in ("incumbent", "candidate"):
            prompt, cached = row.get(f"{arm}_prompt_tokens"), row.get(f"{arm}_cached_tokens")
            valid = type(prompt) is int and type(cached) is int and prompt >= cached >= 0
            require(valid, f"{label} {arm} prompt/cache counts must be nonnegative integers", errors)
            if valid:
                gaps[arm] = cached - prompt
                require(row.get(f"{arm}_cached_minus_prompt") == gaps[arm],
                        f"{label} {arm} cache gap must equal cached minus prompt tokens", errors)
        require(len(gaps) == 2 and gaps["candidate"] < gaps["incumbent"],
                f"{label} must retain the failed cache-gap measurement", errors)
        require(candidate <= bound and row.get("ttft_within_bound") is True,
                f"{label} cache-gap waiver cannot waive a TTFT failure", errors)
    else:
        errors.append(f"{label} rule must name only the observed TTFT or cache-gap failure")


def validate_parity_waiver_evidence(root: Path, release: str, gate: Any, waived: dict[str, Any],
                                    probe: str, label: str, errors: list[str]) -> None:
    """Match a new waiver to the actual /2 verdict's entire failing set."""
    from agent_parity import ContractVersionError, input_contract, judge_position

    if not isinstance(gate, dict):
        errors.append(f"{label} must cite an observed failed parity gate")
        return
    require(gate.get("status") == "failed-founder-waived" and gate.get("raw_passed") is False
            and gate.get("accepted_under_exact_waiver") is True,
            f"{label} must retain the observed failed parity status", errors)
    reference = gate.get("repository_path")
    path = bound_file(root, reference)
    if (not isinstance(reference, str) or Path(reference).is_absolute() or path is None
            or not path.is_relative_to((root / "releases" / release / "qualification").resolve())):
        errors.append(f"{label} must bind a same-release raw parity verdict")
        return
    require(sha256_file(path) == gate.get("sha256"),
            f"{label} raw parity SHA-256 must match verdict bytes", errors)
    verdict = load_json(path)
    require(verdict.get("passed") is False and verdict.get("contract_version") == 2
            and verdict.get("rule") == "p16-agent-parity/2",
            f"{label} must retain a failed contract-2 parity verdict", errors)
    jobs = verdict.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        errors.append(f"{label} raw parity verdict must contain jobs")
        return
    comparisons = {}
    for name, job in jobs.items():
        if not isinstance(job, dict):
            errors.append(f"{label} raw parity job must be an object")
            return
        if job.get("judged") is False and job.get("passed") is not False:
            continue
        comparisons[name] = {"positions": job.get("paired_positions")}
    try:
        input_contract({"contract_version": 2, "rule": "p16-agent-parity/2", "jobs": comparisons})
    except ContractVersionError:
        errors.append(f"{label} raw parity verdict must retain complete paired measurements")
        return
    failing = [(name, row, judge_position(row)) for name, job in comparisons.items()
               for row in job["positions"] if judge_position(row)]
    if len(failing) != 1:
        errors.append(f"{label} must waive exactly the observed failing position and no other failure")
        return
    name, row, failures = failing[0]
    require(name == waived.get("job") and row.get("position") == waived.get("position")
            and row.get("label") == waived.get("label"),
            f"{label} job and position must match the raw parity failure", errors)
    for arm in ("incumbent", "candidate"):
        for source, target in (("server_ttft_seconds", "ttft_s"), ("prompt_tokens", "prompt_tokens"),
                               ("cached_tokens", "cached_tokens")):
            require(row.get(f"{arm}_{source}") == waived.get(f"{arm}_{target}"),
                    f"{label} {arm}_{target} must match the raw parity measurement", errors)
    expected = "ttft " if "candidate TTFT" in str(waived.get("rule")) else "cached-prompt "
    require(len(failures) == 1 and failures[0].startswith(expected),
            f"{label} rule must match the sole observed failure, not broaden its scope", errors)


def validate_gate_waivers(root: Path, release: str, manifest: dict[str, Any],
                          qualification: dict[str, Any], errors: list[str]) -> None:
    """Never transfer a predecessor waiver or broaden the failure it disposes.

    Published projections lack release/candidate or complete raw-position bindings.
    Their exact original bytes retain only their recorded historical scope; the
    held v0.16.1 explicitly kept v0.16.0's records. No exception admits a successor.
    New parity waivers require release identity and a bound raw /2 verdict. Product
    candidate identity is checked only after route acceptance records the commit.
    """
    frozen = {
        ("v0.16.0", "rtx5090_restore_waiver"):
            "66ba8104c435f12f2c4740b5a0c0fe57047b4b4c5eb818072a4e28a1f083491f",
        ("v0.16.0", "rtx4090_speed_waiver"):
            "92b94c4a1beeb37917b5a086d740af66d6109b59724f0afb012aac73d20b21f3",
        ("v0.16.1", "rtx5090_restore_waiver"):
            "66ba8104c435f12f2c4740b5a0c0fe57047b4b4c5eb818072a4e28a1f083491f",
        ("v0.16.1", "rtx4090_speed_waiver"):
            "92b94c4a1beeb37917b5a086d740af66d6109b59724f0afb012aac73d20b21f3",
        ("v0.16.2", "rtx5090_restore_waiver"):
            "b8f6e26409095b3d8a2a5a5ff9af571f3b0440d5282d8804d88f5e91cba1224d",
        ("v0.16.2", "rtx4090_restore_waiver"):
            "4127964fc0d111cd847dda85655a78d5deb9422fa9103e404a5de143fb523153",
        ("v0.16.2", "rtx3090_sibling_waiver"):
            "f0c17efe60e7a1bb81702cb63e1c44b149d333d54177369036ffa19e140376a6",
    }
    gates = qualification.get("observed_gates", {})
    if not isinstance(gates, dict):
        return
    for name, binding in gates.items():
        if not (name.endswith("_waiver")
                or isinstance(binding, dict) and binding.get("status") == "waived-by-founder"):
            continue
        label = f"qualification.observed_gates.{name}"
        match = re.fullmatch(r"(rtx5090|rtx4090|rtx3090)_(speed|restore|sibling)_waiver", name)
        if match is None or not isinstance(binding, dict):
            errors.append(f"{label} must identify its lane and observed speed/restore/sibling gate")
            continue
        lane, probe = match.groups()
        require(binding.get("status") == "waived-by-founder",
                f"{label}.status must be waived-by-founder", errors)
        original_hash = frozen.get((release, name))
        directory_release = "v0.16.0" if release == "v0.16.1" and original_hash else release
        reference = binding.get("repository_path")
        path = bound_file(root, reference)
        if (not isinstance(reference, str) or Path(reference).is_absolute() or path is None
                or not path.is_relative_to(
                    (root / "releases" / directory_release / "qualification").resolve())):
            errors.append(f"{label} waiver must belong to this release's qualification")
            continue
        digest = sha256_file(path)
        require(digest == binding.get("sha256"), f"{label} SHA-256 must match waiver bytes", errors)
        waiver = load_json(path)
        legacy = waiver.get("artifact_type") == "p16_founder_gate_waiver"
        require(waiver.get("schema_version") == 1 and waiver.get("artifact_type") in (
            "p16_founder_gate_waiver", "omp_ninfer_founder_gate_waiver"),
            f"{label} must be a schema-1 founder gate waiver", errors)
        require(waiver.get("lane") == lane, f"{label} lane must match the observed gate", errors)
        component = manifest.get("components", {}).get("ninfer", {}) if lane == "rtx5090" else next(
            (row for row in manifest.get("components", {}).get("ninfer_variants", [])
             if row.get("id") == f"{lane}-windows-native"), {})
        subject = waiver.get("subject")
        if not isinstance(subject, dict):
            errors.append(f"{label}.subject must bind the current component")
            continue
        expected_subject = {"source": component.get("source_commit")}
        if legacy and probe == "speed":
            expected_subject["package_sha256"] = component.get("package_sha256")
            for key, target in (("server_sha256_prefix", "server_binary_sha256"),
                                ("config_sha256_prefix", "configuration_sha256")):
                prefix = subject.get(key)
                require(isinstance(prefix, str) and re.fullmatch(r"[0-9a-f]{8}", prefix) is not None
                        and str(component.get(target, "")).startswith(prefix),
                        f"{label}.subject.{key} must match the current native component", errors)
        else:
            expected_subject.update(component=component.get("release_tag"),
                                    server_sha256=component.get("server_binary_sha256"))
            if lane == "rtx5090":
                expected_subject["image"] = component.get("oci_reference")
            else:
                expected_subject.update(package=component.get("package_name"),
                                        package_sha256=component.get("package_sha256"))
        for field, expected in expected_subject.items():
            require(expected is not None and subject.get(field) == expected,
                    f"{label}.subject.{field} must match the current lane component", errors)
        if original_hash:
            require(digest == original_hash,
                    f"{label} must retain the exact historical waiver scope and measurements", errors)
            continue
        candidate = qualification.get("documented_route_acceptance", {}).get("candidate_commit")
        require(waiver.get("release") == release,
                f"{label} release must match the carrying release", errors)
        if candidate is not None:
            require(isinstance(candidate, str) and GIT_SHA_RE.fullmatch(candidate) is not None
                    and waiver.get("candidate") == candidate,
                    f"{label} candidate must match this release's recorded candidate commit", errors)
        positions = waiver.get("waived")
        if legacy or probe == "speed" or not isinstance(positions, list) or len(positions) != 1:
            errors.append(f"{label} must waive exactly one observed parity position")
            continue
        gate = gates.get(f"{lane}_agent_parity")
        raw = waiver.get("raw_verdict")
        require(isinstance(raw, dict) and raw.get("passed") is False
                and isinstance(raw.get("evidence_sha256"), dict) and isinstance(gate, dict)
                and raw["evidence_sha256"].get("agent-verdict.json") == gate.get("sha256"),
                f"{label} must bind the observed raw parity verdict hash", errors)
        validate_waived_position(positions[0], probe, label, errors)
        if isinstance(positions[0], dict):
            validate_parity_waiver_evidence(root, release, gate, positions[0], probe, label, errors)


def validate_review_ledger(
    root: Path,
    release: Any,
    qualification: dict[str, Any],
    errors: list[str],
) -> None:
    """A ready G4 summary must restate the closed, approved council ledger it pins.

    The qualification's G4 entry is a copy and the ledger is the record. Nothing read the ledger,
    so a G4 summary marked passed over a pending ledger verified ready (#100).
    """
    gates = qualification.get("observed_gates")
    gate = gates.get("g4_review") if isinstance(gates, dict) else None
    if gate is None:
        # Earlier published releases predate a mandatory machine-bound G4 ledger.
        require((product_version(release) or (0, 0, 0)) < (0, 15, 1),
                "qualification.observed_gates.g4_review is required in ready mode", errors)
        return
    label = "qualification.observed_gates.g4_review"
    if not isinstance(gate, dict):
        errors.append(f"{label} must be an object")
        return
    require(gate.get("status") == "passed", f"{label}.status must be passed in ready mode", errors)
    reference = gate.get("repository_path")
    path = bound_file(root, reference)
    if path is None:
        errors.append(f"{label}.repository_path must name the checked-in review ledger")
        return
    require(sha256_file(path) == gate.get("sha256"),
            f"{label}.sha256 must match the review ledger bytes", errors)
    ledger = load_json(path)
    require(ledger.get("artifact_type") == "omp_ninfer_review_ledger"
            and ledger.get("release") == release,
            f"{reference} must be this release's review ledger", errors)
    # Closed means the ledger and every council it binds; a carried review has no council run.
    statuses = {"status": ledger.get("status")}
    statuses.update({f"{key}.status": value.get("status") for key, value in ledger.items()
                     if isinstance(value, dict) and "review_id" in value})
    for field, status in statuses.items():
        require(isinstance(status, str) and CLOSED_REVIEW_STATUS_RE.fullmatch(status) is not None,
                f"{reference} {field} {status!r} is not closed", errors)
    require(ledger.get("approval_granted") is True, f"{reference} must grant G4 approval", errors)
    restated = {"ledger_status": "status", "approval_granted": "approval_granted"}
    restated.update({field: field for field in ("publication_authorized",
                                                "public_route_acceptance_granted")
                     if field in gate})
    for field, source in restated.items():
        require(gate.get(field) == ledger.get(source),
                f"{label}.{field} must equal the review ledger's {source}", errors)


def review_subject_errors(root: Path, release: str, ledger: dict[str, Any],
                          manifest: dict[str, Any]) -> list[str]:
    """Bind product subjects to the plan/candidate interval and runtime subjects to components."""
    errors: list[str] = []
    components = manifest.get("components", {})
    variant_sources = [row.get("source_commit") for row in components.get("ninfer_variants", [])
                       if isinstance(row, dict)]
    component_sources = {
        # A runtime council reviews the container source or, when only native lanes are
        # re-cut, a native lane's source. Either is a source this release ships.
        "native_runtime": [components.get("ninfer", {}).get("source_commit"), *variant_sources],
        "native_component_delta": variant_sources,
    }
    for section, sources in component_sources.items():
        if section not in ledger:
            continue
        record = ledger[section]
        source = record.get("source_commit") if isinstance(record, dict) else None
        require(isinstance(source, str) and GIT_SHA_RE.fullmatch(source) is not None
                and source in sources,
                f"{section}.source_commit {source!r} must match a released component source "
                f"commit in {sources!r}", errors)
    tooling = ledger.get("product_tooling")
    if not isinstance(tooling, dict):
        errors.append("review ledger product_tooling must identify its reviewed and stage commits")
        return errors
    stage = tooling.get("stage_commit")
    if not isinstance(stage, str) or GIT_SHA_RE.fullmatch(stage) is None:
        errors.append(f"product_tooling.stage_commit {stage!r} must be a full commit")
        return errors
    known: dict[str, bool] = {}

    def in_history(commit: str) -> bool:
        if commit not in known:
            known[commit] = subprocess.run(
                ["git", "-C", str(root), "cat-file", "-e", f"{commit}^{{commit}}"],
                capture_output=True,
            ).returncode == 0
        return known[commit]

    if not in_history(stage):
        errors.append(f"product_tooling.stage_commit {stage} is not in local git history "
                      "(full history is required to verify review subjects)")
        return errors
    plan = f"releases/{release}/plan.json"
    plan_start = None
    if subprocess.run(["git", "-C", str(root), "cat-file", "-e", f"{stage}:{plan}"],
                      capture_output=True).returncode == 0:
        added = subprocess.run(
            ["git", "-C", str(root), "log", "--reverse", "--diff-filter=A", "--format=%H",
             stage, "--", plan], capture_output=True, text=True, encoding="utf-8",
        )
        commits = added.stdout.splitlines()
        if added.returncode != 0 or not commits:
            errors.append(f"release plan addition for stage_commit {stage} is not in local git "
                          "history (full history is required to verify review subjects)")
            return errors
        plan_start = commits[0]
    elif (product_version(release) or (0, 0, 0)) >= (0, 20, 0):
        errors.append(f"product_tooling.stage_commit {stage} must contain {plan}")
        return errors
    subjects = [("product_tooling.reviewed_commit", tooling.get("reviewed_commit"))]
    epochs = tooling.get("epochs", [])
    if not isinstance(epochs, list):
        errors.append("product_tooling.epochs must be an array of reviewed subjects")
    else:
        subjects.extend((f"product_tooling.epochs[{index}].reviewed_commit",
                         epoch.get("reviewed_commit") if isinstance(epoch, dict) else None)
                        for index, epoch in enumerate(epochs))
        frozen_subjects: dict[str, Any] = {}
        for index, record in enumerate([tooling, *epochs]):
            if not isinstance(record, dict):
                continue
            digest = record.get("receipt_digests", {}).get("frozen-subject.json")
            if not isinstance(digest, str):
                continue
            reviewed = record.get("reviewed_commit")
            if digest in frozen_subjects:
                require(reviewed == frozen_subjects[digest],
                        f"product_tooling review {index} must name the same reviewed_commit "
                        "as its identical frozen subject receipt", errors)
            frozen_subjects[digest] = reviewed
    ancestry: dict[tuple[str, str], bool] = {}
    for label, reviewed in subjects:
        if not isinstance(reviewed, str) or GIT_SHA_RE.fullmatch(reviewed) is None:
            errors.append(f"{label} {reviewed!r} for stage_commit {stage} must be a full commit")
            continue
        if not in_history(reviewed):
            errors.append(f"{label} {reviewed} for stage_commit {stage} is not in local git "
                          "history (full history is required to verify review subjects)")
            continue
        bounds = [(reviewed, stage,
                   f"{label} {reviewed} must be the stage_commit {stage} or its ancestor")]
        if plan_start is not None:
            bounds.append((plan_start, reviewed,
                           f"{label} {reviewed} for stage_commit {stage} must be the plan addition "
                           f"{plan_start} or its descendant"))
        for ancestor, descendant, message in bounds:
            pair = (ancestor, descendant)
            if pair not in ancestry:
                ancestry[pair] = subprocess.run(
                    ["git", "-C", str(root), "merge-base", "--is-ancestor", ancestor, descendant],
                    capture_output=True,
                ).returncode == 0
            require(ancestry[pair], message, errors)
    return errors


def validate_review_subjects(root: Path, release: str, manifest: dict[str, Any],
                             qualification: dict[str, Any], errors: list[str]) -> None:
    """History-dependent ready check; published releases retain their original review contract."""
    if (product_version(release) or (0, 0, 0)) < (0, 20, 0):
        return
    gates = qualification.get("observed_gates")
    gate = gates.get("g4_review") if isinstance(gates, dict) else None
    path = bound_file(root, gate.get("repository_path")) if isinstance(gate, dict) else None
    if path is not None:
        errors.extend(review_subject_errors(root, release, load_json(path), manifest))


def validate_native_lead_recovery(summary: Any, stopped_owner_power: Any,
                                  label: str, errors: list[str]) -> None:
    """A lead recovery is observed stopped state, not a replacement wrapper-audit pass."""
    if not isinstance(summary, dict):
        errors.append(f"{label} must carry lead recovery observations")
        return
    for field, expected in (
        ("status", "restored-by-lead"), ("outcome", "graceful"), ("sessions_refused", 0),
        ("runtime_record_absent", True), ("gpu_owner_lease_absent", True),
        ("all_native_tasks_ready", True), ("server_processes", 0), ("port_18082_listeners", 0),
    ):
        require(type(summary.get(field)) is type(expected) and summary[field] == expected,
                f"{label}.{field} must be {expected!r}", errors)
    power = summary.get("power_limit_w")
    require(isinstance(power, (int, float)) and not isinstance(power, bool)
            and power == stopped_owner_power,
            f"{label}.power_limit_w must equal the stopped owner power from native census evidence",
            errors)


def _validate_native_refused_stop(observed: dict, label: str, errors: list[str]) -> None:
    action = observed.get("action")
    require(isinstance(action, str)
            and re.fullmatch(r"Control-Release\.ps1 -Action Stop(?: after .+)?", action) is not None,
            f"{label}.action must identify Control-Release.ps1 -Action Stop", errors)
    require(observed.get("outcome") == "graceful_incomplete_shutdown",
            f"{label}.outcome must be graceful_incomplete_shutdown", errors)
    refused = observed.get("sessions_refused")
    require(isinstance(refused, int) and not isinstance(refused, bool) and refused >= 1,
            f"{label}.sessions_refused must be an integer >= 1", errors)
    require(observed.get("shutdown_complete") is False,
            f"{label}.shutdown_complete must be false", errors)


def public_native_failure_summary(observed: dict) -> dict:
    """Publish bounded failure facts and digests, never the private exception or action suffix."""
    if observed.get("probe") == "compaction":
        result = {
            "probe": "compaction",
            "error": {"kind": "probe-error",
                      "sha256": hashlib.sha256(observed["error"].encode("utf-8")).hexdigest()},
            "timeout_seconds": observed["timeout_seconds"],
            "http_status_counts": {status: count for status, count in observed["http_status_counts"].items()
                                   if re.fullmatch(r"[1-5][0-9]{2}", status) and type(count) is int},
        }
        if isinstance(observed.get("managed_stop"), dict):
            result["managed_stop"] = public_native_failure_summary(observed["managed_stop"])
        return result
    return {"action": "Control-Release.ps1 -Action Stop",
            "outcome": "graceful_incomplete_shutdown",
            "sessions_refused": observed["sessions_refused"], "shutdown_complete": False}


def validate_native_route_waiver(
    root: Path, release: str, candidate: str, lane: str, failed_phase: Any,
    reference: Any, errors: list[str], *, window_failure: Any, stopped_owner_census: Any,
    probe_acceptance: Any,
) -> bool:
    """Bind a refused Stop or failed compaction probe, never a passing native campaign."""
    before = len(errors)
    label = f"{lane} native campaign waiver"
    require(lane in NATIVE_ROUTE_LANES and failed_phase in ("structured-outage", "native-probes"),
            f"{label} must name the structured-outage or native-probes native campaign phase", errors)
    if not isinstance(reference, dict):
        errors.append(f"{label} must bind a repository file and SHA-256")
        return False
    name = reference.get("repository_path")
    path = bound_file(root, name)
    if (not isinstance(name, str) or Path(name).is_absolute() or path is None
            or not path.is_relative_to((root / "releases" / release / "qualification").resolve())):
        errors.append(f"{label} must name a file inside this release's qualification directory")
        return False
    require(sha256_file(path) == reference.get("sha256"),
            f"{label} SHA-256 must match repository file bytes", errors)
    waiver = load_json(path)
    require(waiver.get("artifact_type") == "omp_ninfer_founder_gate_waiver"
            and waiver.get("schema_version") == 1
            and waiver.get("status") == "waived-by-founder"
            and waiver.get("observed_status") == "failed"
            and waiver.get("documented_route_status") == "passed",
            f"{label} must preserve the failed campaign and passed documented route", errors)
    for field, expected in (("release", release), ("candidate", candidate), ("lane", lane),
                            ("failed_phase", failed_phase)):
        require(waiver.get(field) == expected,
                f"{label} {field} must match the native campaign", errors)
    require(isinstance(candidate, str) and GIT_SHA_RE.fullmatch(candidate) is not None,
            f"{label} candidate must be a full commit", errors)
    require_sha(waiver.get("provenance", {}).get("source_sha256"),
                f"{label} founder record SHA-256", errors)
    observed = waiver.get("observed_summary")
    if not isinstance(observed, dict):
        failure_kind = "probe" if failed_phase == "native-probes" else "managed Stop"
        errors.append(f"{label} must identify the observed {failure_kind} failure")
        observed = {}
    observed_fields = ("action", "outcome", "sessions_refused", "shutdown_complete")
    if failed_phase == "native-probes":
        # This extension covers the observed compaction timeout, not arbitrary probe failures.
        observed_fields = ("probe", "error", "timeout_seconds", "http_status_counts")
        require(observed.get("probe") == "compaction",
                f"{label} observed_summary.probe must identify compaction", errors)
        require(isinstance(observed.get("error"), str) and bool(observed["error"].strip()),
                f"{label} observed_summary.error must identify the probe error", errors)
        timeout = observed.get("timeout_seconds")
        require(type(timeout) is int and timeout > 0,
                f"{label} observed_summary.timeout_seconds must be a positive integer", errors)
        counts = observed.get("http_status_counts")
        require(isinstance(counts, dict) and bool(counts) and all(
            isinstance(status, str) and re.fullmatch(r"[1-5][0-9]{2}", status) is not None
            and type(count) is int and count > 0 for status, count in counts.items()),
            f"{label} observed_summary.http_status_counts must record HTTP statuses and positive integer counts",
            errors)
        if "managed_stop" in observed:
            stop = observed["managed_stop"]
            require(isinstance(stop, dict),
                    f"{label} observed_summary.managed_stop must identify the subsequent refused Stop", errors)
            _validate_native_refused_stop(stop if isinstance(stop, dict) else {},
                                          f"{label} observed_summary.managed_stop", errors)
    else:
        _validate_native_refused_stop(observed, f"{label} observed_summary", errors)
    evidence = waiver.get("evidence_sha256", {})
    for name in ("documented-route.json", "window-failure.json", "driver-window.json",
                 "lead-restoration.out", "pre-window-census.json"):
        require_sha(evidence.get(name), f"{label} {name} SHA-256", errors)
    if failed_phase == "native-probes":
        require_sha(evidence.get("compaction-probe.json"), f"{label} compaction-probe.json SHA-256", errors)
        projection = waiver.get("probe_projection_sha256")
        compaction_sha = projection.get("compaction") if isinstance(projection, dict) else None
        require_sha(compaction_sha, f"{label} compaction projection SHA-256", errors)
        compaction = probe_acceptance.get("compaction") if isinstance(probe_acceptance, dict) else None
        require(isinstance(compaction, dict) and compaction_sha == compaction.get("sha256"),
                f"{label} compaction projection SHA-256 must match the campaign's failed proof", errors)
    failure = window_failure if isinstance(window_failure, dict) else {}
    require(failure.get("sha256") == evidence.get("window-failure.json")
            and failure.get("boundary") == failed_phase,
            f"{label} window-failure must bind the original failure digest and phase", errors)
    failure_observed = failure.get("observed_summary", {})
    if (failed_phase == "native-probes" and isinstance(failure_observed, dict)
            and ("managed_stop" in observed or "managed_stop" in failure_observed)):
        observed_fields += ("managed_stop",)
    if failure.get("projection_schema") == 1:
        # The private collector was compared before projection. Re-derive the same public facts
        # from the hash-bound decision rather than requiring its exception text in a receipt.
        try:
            expected_observed = public_native_failure_summary(observed)
        except (KeyError, TypeError, AttributeError):
            expected_observed = None
        require(failure_observed == expected_observed,
                f"{label} window-failure observations must agree with observed_summary", errors)
    else:
        require(isinstance(failure_observed, dict) and all(
            field in observed and field in failure_observed
            and type(failure_observed[field]) is type(observed[field])
            and failure_observed[field] == observed[field]
            for field in observed_fields),
            f"{label} window-failure observations must agree with observed_summary", errors)
    census = stopped_owner_census if isinstance(stopped_owner_census, dict) else {}
    power = census.get("power_limit_w")
    require(census.get("sha256") == evidence.get("pre-window-census.json")
            and census.get("lane") == lane.removesuffix("-native")
            and isinstance(power, (int, float)) and not isinstance(power, bool) and power > 0,
            f"{label} must bind the lane's stopped owner power from native census evidence", errors)
    validate_native_lead_recovery(waiver.get("restoration_summary"), power,
                                  f"{label} restoration_summary", errors)
    return len(errors) == before


def validate_native_campaigns(root: Path, release: str, routes: dict[str, Any],
                              errors: list[str]) -> dict[str, dict]:
    """Documented blocks and the subsequent native campaign have separate raw verdicts."""
    campaigns = routes.get("native_campaigns")
    if campaigns is None:
        require((product_version(release) or (0, 0, 0)) < (0, 18, 0),
                "native_campaigns must retain each native campaign's observed subject", errors)
        return {}  # Historical passed receipts predate the separate campaign summary.
    if not isinstance(campaigns, dict):
        errors.append("native_campaigns must be an object")
        return {}
    route_rows = routes.get("routes", {})
    expected = set(route_rows).intersection(NATIVE_ROUTE_LANES)
    require(set(campaigns) == expected,
            "native_campaigns must name exactly the documented native lanes", errors)
    waived = {}
    for lane, campaign in campaigns.items():
        if not isinstance(campaign, dict):
            errors.append(f"{lane} native campaign must be an object")
            continue
        if (product_version(release) or (0, 0, 0)) >= (0, 18, 0):
            manifest = load_json(root / "releases" / release / "manifest.json")
            validate_native_acceptance_subject(
                campaign, release, routes.get("candidate_commit"),
                manifest.get("components", {}).get("omp", {}), f"{lane} campaign", errors)
            variant = next((item for item in manifest.get("components", {}).get("ninfer_variants", [])
                            if item.get("id") == NATIVE_ROUTE_LANES.get(lane)), {})
            validate_native_installed_record(campaign.get("installed"), variant,
                                             f"{lane} campaign", errors)
        if campaign.get("status") == "passed":
            require("founder_waiver" not in campaign,
                    f"{lane} passed native campaign cannot have a founder waiver", errors)
            continue
        before = len(errors)
        require(campaign.get("status") == "failed",
                f"{lane} native campaign must preserve its failed status", errors)
        validate_native_route_waiver(
            root, release, routes.get("candidate_commit"), lane, campaign.get("failed_phase"),
            campaign.get("founder_waiver"), errors, window_failure=campaign.get("window_failure"),
            stopped_owner_census=campaign.get("stopped_owner_census"),
            probe_acceptance=campaign.get("probe_acceptance"))
        row = route_rows.get(lane, {})
        binding = campaign.get("founder_waiver")
        waiver_path = bound_file(root, binding.get("repository_path") if isinstance(binding, dict) else None)
        if waiver_path is not None:
            require(load_json(waiver_path).get("evidence_sha256", {}).get("documented-route.json")
                    == row.get("sha256"),
                    f"{lane} waived campaign must bind the original documented-route digest", errors)
        path = bound_file(root, row.get("receipt"))
        require(row.get("status") == "passed" and path is not None
                and sha256_file(path) == row.get("sha256"),
                f"{lane} waived campaign must retain its hash-bound passed route receipt", errors)
        if path is not None:
            from documented_route import LANES
            receipt = load_json(path)
            steps = receipt.get("steps", [])
            require(receipt.get("artifact_type") == "omp_ninfer_documented_route_run"
                    and receipt.get("lane") == lane and receipt.get("status") == "passed"
                    and receipt.get("clone_commit") == routes.get("candidate_commit")
                    and lane in LANES
                    and [step.get("slug") for step in steps] == [step.slug for step in LANES[lane]],
                    f"{lane} waived campaign route must pass all candidate-bound documented steps", errors)
            require(bool(steps) and all(
                (step.get("status") == "passed"
                 or (step.get("slug") == "clone-and-verify"
                     and step.get("status") == "substituted"
                     and isinstance(step.get("substitution"), str)
                     and bool(step["substitution"].strip())))
                and isinstance(step.get("block_sha256"), str)
                and SHA256_RE.fullmatch(step["block_sha256"]) is not None
                and step.get("executed_sha256") == step["block_sha256"] for step in steps),
                f"{lane} waived campaign route must execute the bundled bytes", errors)
        if len(errors) == before:
            waived[lane] = campaign
    return waived


def validate_native_restoration(root: Path, release: str, routes: dict[str, Any],
                                waived: dict[str, dict], errors: list[str]) -> None:
    """Never aggregate a lead-restored lane as a passing wrapper restoration audit."""
    reference = routes.get("restoration_receipt")
    if not isinstance(reference, dict):
        require(not waived, "waived native campaigns must bind a restoration receipt", errors)
        return
    path = bound_file(root, reference.get("repository_path"))
    require(path is not None and sha256_file(path) == reference.get("sha256"),
            "native restoration must bind the checked-in receipt bytes", errors)
    if path is None:
        return
    restoration = load_json(path)
    expected_status = "passed-with-founder-waiver" if waived else "passed"
    require(restoration.get("status") == expected_status,
            f"aggregate restoration status must be {expected_status}", errors)
    require(restoration.get("release") == release,
            "native restoration must match the routes' release", errors)
    # Published restoration evidence predates candidate and per-lane status fields. A new
    # lead recovery must carry both; historical all-passed receipts are not rewritten.
    if waived or "candidate_commit" in restoration:
        require(restoration.get("candidate_commit") == routes.get("candidate_commit"),
                "native restoration must match the routes' candidate", errors)
    for lane in NATIVE_ROUTE_LANES:
        native = restoration.get(lane.removesuffix("-native"))
        if lane not in routes.get("routes", {}) and native is None:
            continue
        if lane not in waived:
            require(isinstance(native, dict) and native.get("status", "passed") == "passed",
                    f"{lane} unwaived restoration must be passed", errors)
            continue
        campaign = waived[lane]
        require(isinstance(native, dict)
                and native.get("founder_waiver") == campaign["founder_waiver"],
                f"{lane} restoration must retain the founder waiver binding", errors)
        validate_native_lead_recovery(
            native, campaign["stopped_owner_census"]["power_limit_w"],
            f"{lane} lead restoration", errors)


def composed_native_waivers(root: Path, release: str, qualification: dict[str, Any],
                            composed: dict[str, Any], errors: list[str]) -> dict[str, dict]:
    """The external installation may be founder-waived, never an all-campaigns pass."""
    reference = qualification.get("composition", {}).get("documented_route_acceptance", {})
    path = bound_file(root, reference.get("repository_path"))
    if path is None or sha256_file(path) != reference.get("sha256"):
        return {}
    routes = load_json(path)
    waived = validate_native_campaigns(root, release, routes, errors)
    validate_native_restoration(root, release, routes, waived, errors)
    if "restoration_receipt" in routes:
        require(composed.get("evidence", {}).get("restoration") == routes["restoration_receipt"],
                "composed acceptance must bind the documented routes' restoration receipt", errors)
    campaigns = routes.get("native_campaigns", {})
    for lane in set(routes.get("routes", {})).intersection(NATIVE_ROUTE_LANES):
        # Historical receipts predate separate campaign rows and record the passed lane directly.
        campaign = campaigns.get(lane, {}) if isinstance(campaigns, dict) else {}
        if "native_campaigns" not in routes:
            campaign = {"status": routes["routes"][lane].get("status")}
        require(composed.get("evidence", {}).get("documented_routes") == {
                    "repository_path": reference.get("repository_path"), "sha256": reference.get("sha256")},
                f"{lane} composed campaign must bind the same documented routes as qualification", errors)
        step = composed.get("steps", {}).get(lane, {})
        require(isinstance(campaign, dict) and isinstance(step, dict)
                and step.get("status") == campaign.get("status")
                and all(step.get(key) == value for key, value in campaign.items()),
                f"{lane} composed native campaign must equal the documented-routes campaign", errors)
        if lane not in waived:
            require(isinstance(campaign, dict) and campaign.get("status") == "passed"
                    and isinstance(step, dict) and step.get("status") == "passed",
                    f"{lane} unwaived composed native campaign must be passed", errors)
            continue
        gpu = lane.removesuffix("-native")
        public_path = root / "releases" / release / "acceptance" / f"{gpu}-public-install.json"
        require(f"{gpu}_public_install" not in composed.get("evidence", {})
                and (not public_path.is_file() or load_json(public_path).get("status") != "passed"),
                f"{lane} waived native campaign cannot also claim public-install acceptance", errors)
        require(any(lane in text and NATIVE_WAIVER_NON_CLAIM in text
                    for text in composed.get("limitations", []) if isinstance(text, str)),
                f"{lane} waived native campaign must disclose the native acceptance non-claim "
                "in composed limitations", errors)
    return waived


def validate_documented_route_acceptance(
    root: Path,
    qualification: dict[str, Any],
    errors: list[str],
) -> None:
    """A ready route-acceptance summary must restate the passed routes evidence it binds.

    Composition writes the summary beside its binding; one left from staging or edited afterwards
    names evidence the release no longer binds (#100).
    """
    composition = qualification.get("composition")
    bound = composition.get("documented_route_acceptance") if isinstance(composition, dict) else None
    summary = qualification.get("documented_route_acceptance")
    if bound is None and summary is None:
        require((product_version(str(qualification.get("release"))) or (0, 0, 0)) < (0, 18, 0),
                "qualification.composition.documented_route_acceptance is required in ready mode",
                errors)
        return
    label = "qualification.composition.documented_route_acceptance"
    if not isinstance(bound, dict):
        errors.append(f"{label} must bind the routes evidence the summary restates")
        return
    path = bound_file(root, bound.get("repository_path"))
    require(bound.get("status") == "passed" and path is not None
            and sha256_file(path) == bound.get("sha256"),
            f"{label} must bind the checked-in passed routes evidence", errors)
    release = qualification.get("release")
    require(path is not None and path.is_relative_to((root / "releases" / str(release)).resolve()),
            f"{label}.repository_path must stay inside release", errors)
    routes = load_json(path) if path is not None else {}
    require(routes.get("release") == release,
            f"{label} receipt release must match qualification release", errors)
    require(routes.get("status") == "passed",
            f"{label} receipt status must be passed", errors)
    if (product_version(str(release)) or (0, 0, 0)) >= (0, 18, 0):
        validate_route_provenance(root, str(release), qualification, routes, errors)
    waived = validate_native_campaigns(root, str(release), routes, errors)
    validate_native_restoration(root, str(release), routes, waived, errors)
    if summary is None:
        return
    if not isinstance(summary, dict):
        errors.append("qualification.documented_route_acceptance must be an object")
        return
    for field, expected, meaning in (
        ("status", "passed", "passed"),
        ("evidence_path", bound.get("repository_path"), f"{label}.repository_path"),
        ("evidence_sha256", bound.get("sha256"), f"{label}.sha256"),
        ("candidate_commit", routes.get("candidate_commit"), "the routes evidence's candidate_commit"),
    ):
        require(summary.get(field) == expected,
                f"qualification.documented_route_acceptance.{field} must be {meaning}", errors)
    for lane in waived:
        require(lane in summary.get("scope", ""),
                f"{lane} waived native campaign must be named in the acceptance scope", errors)
    restoration = summary.get("restoration")
    if waived or isinstance(restoration, dict):
        require(isinstance(restoration, dict)
                and restoration.get("status") == ("passed-with-founder-waiver" if waived else "passed"),
                "qualification restoration summary must preserve the aggregate restoration status", errors)


def frozen_product_candidate(root: Path, release: str, qualification: dict,
                             errors: list[str]) -> str | None:
    """The hash-bound review subject, not a relabelled receipt, owns the route candidate."""
    gate = qualification.get("observed_gates", {}).get("g4_review", {})
    path = bound_file(root, gate.get("repository_path"))
    if (path is None or not path.is_relative_to((root / "releases" / release).resolve())
            or sha256_file(path) != gate.get("sha256")):
        errors.append("acceptance requires a hash-bound frozen product subject in this release")
        return None
    ledger = load_json(path)
    candidate = ledger.get("product_tooling", {}).get("stage_commit")
    if (ledger.get("artifact_type") != "omp_ninfer_review_ledger" or ledger.get("release") != release
            or not isinstance(candidate, str) or GIT_SHA_RE.fullmatch(candidate) is None):
        errors.append("the frozen product subject must name this release and product_tooling.stage_commit")
        return None
    return candidate


def validate_observed_native_client(client: Any, omp: dict, label: str,
                                    errors: list[str]) -> None:
    observed = client if isinstance(client, dict) else {}
    for field, expected in (("version", f"omp/{omp.get('distribution_version')}"),
                            ("binary_sha256", omp.get("binary_sha256"))):
        require(expected is not None and observed.get(field) == expected,
                f"{label} client.{field} must match the observed stock client", errors)


def validate_native_installed_record(installed: Any, variant: dict, label: str,
                                     errors: list[str]) -> None:
    observed = installed if isinstance(installed, dict) else {}
    for field, pin in (("source_commit", "source_commit"), ("package_sha256", "package_sha256"),
                       ("binary_sha256", "server_binary_sha256"),
                       ("config_sha256", "configuration_sha256")):
        require(variant.get(pin) is not None and observed.get(field) == variant[pin],
                f"{label} installed.{field} must match the candidate manifest", errors)


def validate_native_acceptance_subject(receipt: Any, release: str, candidate: str | None,
                                       omp: dict, label: str, errors: list[str]) -> None:
    observed = receipt if isinstance(receipt, dict) else {}
    require(candidate is not None and observed.get("candidate_commit") == candidate,
            f"{label} candidate_commit must match the frozen product subject", errors)
    require(observed.get("release") == release, f"{label} release must match this release", errors)
    validate_observed_native_client(observed.get("client"), omp, label, errors)


def validate_frozen_native_pins(root: Path, release: str, manifest: dict, qualification: dict,
                                errors: list[str]) -> None:
    """A rehashed current manifest cannot silently change what the executed candidate pinned.

    Full-history gates (--check-pins, which fails closed on missing history, and CI's full
    checkout) verify this binding. A documented shallow tag clone cannot retain the pre-tag
    candidate, so it may omit only that unavailable commit's comparison.
    """
    if (product_version(release) or (0, 0, 0)) < (0, 18, 0):
        return
    candidate = frozen_product_candidate(root, release, qualification, errors)
    if candidate is None:
        return
    if (root / ".git").exists():
        probe = subprocess.run(
            ["git", "-C", str(root), "cat-file", "-e", f"{candidate}^{{commit}}"],
            capture_output=True,
        )
        if probe.returncode != 0:
            shallow = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "--is-shallow-repository"],
                capture_output=True,
            )
            if shallow.returncode == 0 and shallow.stdout.strip() == b"true":
                return
    shown = subprocess.run(
        ["git", "-C", str(root), "show", f"{candidate}:releases/{release}/manifest.json"],
        capture_output=True,
    )
    try:
        frozen = json.loads(shown.stdout) if shown.returncode == 0 else None
    except (ValueError, UnicodeError):
        frozen = None
    if not isinstance(frozen, dict) or frozen.get("release") != release:
        errors.append("native acceptance requires the frozen candidate manifest in local git history")
        return
    current = {row["id"]: row for row in manifest.get("components", {}).get("ninfer_variants", [])}
    previous = {row["id"]: row for row in frozen.get("components", {}).get("ninfer_variants", [])}
    require(set(current) == set(previous),
            "native acceptance lane set must match the frozen candidate manifest", errors)
    for lane in current.keys() & previous.keys():
        for field in ("source_commit", "package_sha256", "server_binary_sha256", "configuration_sha256"):
            require(current[lane].get(field) == previous[lane].get(field),
                    f"{lane} {field} must match the frozen candidate manifest", errors)
    for field in ("binary_sha256", "distribution_version"):
        require(manifest.get("components", {}).get("omp", {}).get(field)
                == frozen.get("components", {}).get("omp", {}).get(field),
                f"native client {field} must match the frozen candidate manifest", errors)


def validate_route_provenance(root: Path, release: str, qualification: dict, routes: dict,
                              errors: list[str]) -> None:
    """Re-derive composition's claims after the final pin dance, including each raw route."""
    from documented_route import LANES, lane_blocks
    candidate = frozen_product_candidate(root, release, qualification, errors)
    require(candidate is not None and routes.get("candidate_commit") == candidate,
            "documented routes candidate_commit must match the frozen product subject", errors)
    manifest_path = root / "releases" / release / "manifest.json"
    manifest = load_json(manifest_path) if manifest_path.is_file() else {}
    omp = manifest.get("components", {}).get("omp", {})
    variants = {variant.get("id") for variant in manifest.get("components", {}).get("ninfer_variants", [])}
    expected = {lane for lane in LANES if lane not in NATIVE_ROUTE_LANES
                or NATIVE_ROUTE_LANES[lane] in variants}
    rows = routes.get("routes", {})
    if not isinstance(rows, dict):
        errors.append("documented routes routes must be an object")
        return
    require(set(rows) == expected, "documented routes must name exactly the manifest's lanes", errors)
    document = root / "docs" / "QUICKSTART.md"
    require(document.is_file() and sha256_file(document) == routes.get("current_document_sha256"),
            "documented routes current_document_sha256 must match the current guide bytes", errors)
    require(routes.get("executed_blocks_match_current") is True,
            "documented routes must retain executed_blocks_match_current", errors)
    addresses = {}
    for lane, row in rows.items():
        if lane not in expected or not isinstance(row, dict):
            errors.append(f"documented routes has an invalid lane {lane!r}")
            continue
        try:
            blocks = lane_blocks(document, lane)
        except (OSError, KeyError, ValueError) as error:
            errors.append(f"{lane} current guide blocks cannot be derived: {error}")
            continue
        addresses[lane] = [{"slug": step.slug, "heading": step.heading, "index": step.index,
                            "sha256": block.sha256} for step, block in blocks]
        path = bound_file(root, row.get("receipt"))
        require(row.get("status") == "passed" and path is not None
                and sha256_file(path) == row.get("sha256"),
                f"{lane} route must retain its hash-bound passed runner receipt", errors)
        if path is None:
            continue
        receipt = load_json(path)
        try:
            pins.require_route_restart(receipt, manifest, lane)
        except ValueError as error:
            errors.append(str(error))
        require(receipt.get("artifact_type") == "omp_ninfer_documented_route_run"
                and receipt.get("lane") == lane and receipt.get("status") == "passed",
                f"{lane} runner receipt must pass for this lane", errors)
        require(candidate is not None and receipt.get("clone_commit") == candidate,
                f"{lane} clone_commit must match the frozen product subject", errors)
        require(receipt.get("document_sha256") == routes.get("document_sha256"),
                f"{lane} document_sha256 must match the executed guide", errors)
        steps = receipt.get("steps", [])
        require(isinstance(steps, list) and len(steps) == len(blocks) and all(
            isinstance(observed, dict) and observed.get("slug") == step.slug
            and observed.get("block_sha256") == observed.get("executed_sha256") == block.sha256
            and (observed.get("status") == "passed" or (
                step.slug == "clone-and-verify" and observed.get("status") == "substituted"
                and isinstance(observed.get("substitution"), str) and observed["substitution"].strip()))
            for observed, (step, block) in zip(steps, blocks)),
            f"{lane} runner must execute every current documented block unchanged", errors)
        if lane in NATIVE_ROUTE_LANES:
            validate_native_acceptance_subject(row, release, candidate, omp, f"{lane} route", errors)
            variant = next(item for item in manifest["components"]["ninfer_variants"]
                           if item["id"] == NATIVE_ROUTE_LANES[lane])
            validate_native_installed_record(row.get("installed"), variant, f"{lane} route", errors)
            validate_native_acceptance_subject(receipt, release, candidate, omp,
                                               f"{lane} runner", errors)
            validate_native_installed_record(receipt.get("installed"), variant,
                                             f"{lane} runner", errors)
    require(routes.get("current_block_addresses") == addresses,
            "documented routes current_block_addresses must match the re-derived guide blocks", errors)


def runtime_contract_lanes(manifest: dict[str, Any]) -> dict[str, str]:
    """Derive display labels without changing the manifest's component identities."""
    components = manifest.get("components", {})
    tag = components.get("ninfer", {}).get("release_tag", "")
    match = re.fullmatch(r"v\d+\.\d+\.\d+-qwen(?:38|4)-5090-(beta\.\d+)", tag)
    lanes = {"rtx5090-container": f"RTX 5090 {match[1]} container"} if match else {}
    for variant in components.get("ninfer_variants", []):
        match = re.fullmatch(r"(v\d+\.\d+\.\d+)-qwen38-(3090|4090)-(beta\.\d+)",
                            variant.get("release_tag", ""))
        if match:
            lanes[variant["id"]] = f"RTX {match[2]} native Windows {match[1]}-{match[3]}"
    return lanes


def validate_exact_lane_set(
    manifest: dict[str, Any],
    compatibility: dict[str, Any],
    qualification: dict[str, Any],
    errors: list[str],
) -> None:
    manifest_variant_ids = {
        item.get("id")
        for item in manifest.get("components", {}).get("ninfer_variants", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    compatibility_variant_ids = {
        item.get("id")
        for item in compatibility.get("runtime_variants", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    qualification_variants = qualification.get("composition", {}).get(
        "native_runtime_variants"
    )
    qualification_variant_ids = (
        set(qualification_variants)
        if isinstance(qualification_variants, dict)
        else set()
    )
    require(
        manifest_variant_ids == compatibility_variant_ids,
        "ready components.ninfer_variants ids must exactly match compatibility.runtime_variants ids",
        errors,
    )
    require(
        isinstance(qualification_variants, dict),
        "qualification.composition.native_runtime_variants must be an object in ready mode",
        errors,
    )
    require(
        manifest_variant_ids == qualification_variant_ids,
        "ready components.ninfer_variants ids must exactly match qualification.composition.native_runtime_variants keys",
        errors,
    )
    if (product_version(str(manifest.get("release"))) or (0, 0, 0)) >= (0, 18, 0):
        expected = set(runtime_contract_lanes(manifest).values())
        rows = compatibility.get("runtime_contracts")
        require(isinstance(rows, list) and len(rows) == len(expected)
                and {row.get("lane") for row in rows if isinstance(row, dict)} == expected
                and len(expected) == 1 + len(manifest_variant_ids),
                "compatibility.runtime_contracts lanes must name exactly the manifest runtime components",
                errors)


# The capability an 18.2.3 client uses to continue a session whose server restarted. The
# vocabulary is release-specific, so the timeless floor lives in render_compatibility and this
# binding lives here, where the release's own receipts are readable.
CONTINUATION_CAPABILITY = "durable-checkpoint"


def validate_continuation_capability(
    root: Path,
    release: Any,
    compatibility: dict[str, Any],
    errors: list[str],
) -> None:
    """A profile whose receipt observed a restart continuation must still advertise it.

    Dropping the capability while keeping the receipt leaves the continuation on paper and
    silently withdraws the continuation OMP selects the lane for; the allowlist alone cannot see
    the removal, because a shorter capability list is still a subset of the vocabulary. A
    preview profile keeps its receipt too, so the binding does not depend on status.
    """
    for profile_item in compatibility.get("profiles", []):
        if not isinstance(profile_item, dict):
            continue
        receipt = profile_item.get("acceptance_receipt")
        url = receipt.get("url") if isinstance(receipt, dict) else None
        if not isinstance(url, str):
            continue
        receipt_path = root / "releases" / str(release) / "acceptance" / url.rsplit("/", 1)[-1]
        if not receipt_path.is_file():
            continue
        observed = load_json(receipt_path).get("live_acceptance", {})
        if not isinstance(observed, dict):
            continue
        if observed.get("documented_server_restart_nonce_returned") is not True:
            continue
        capabilities = profile_item.get("runtime", {}).get("capabilities")
        require(
            isinstance(capabilities, list) and CONTINUATION_CAPABILITY in capabilities,
            f"compatibility {profile_item.get('id')} binds a receipt that observed the documented "
            f"restart continuation but does not advertise {CONTINUATION_CAPABILITY}",
            errors,
        )


def validate_client_profile_predicates(compatibility: dict[str, Any], errors: list[str]) -> None:
    """Every profile must pass the lifecycle predicates the pinned OMP client parses it with.

    The client reads the whole authority before any appliance command and rejects the file when
    one profile breaks them - a qualified profile is a released, installable one with acceptance
    and a qualified GPU runtime, and a blocked or unsupported one is never installable - so a
    single mislabelled profile takes the diagnostic and lifecycle commands away from every
    platform. Historical authorities that break them stay renderable, and the pre-GA beta
    fixtures keep validating; an installable GA release's may not.
    """
    for profile_item in compatibility.get("profiles", []):
        if not isinstance(profile_item, dict):
            continue
        status = profile_item.get("status")
        installable = profile_item.get("installable") is True
        gpu_status = profile_item.get("gpu_qualification", {}).get("status")
        if status == "qualified":
            require(
                profile_item.get("acceptance_receipt") is not None
                and gpu_status == "qualified"
                and installable,
                f"compatibility {profile_item.get('id')} is qualified without acceptance, a "
                "qualified GPU runtime and installability; the OMP client rejects the authority",
                errors,
            )
        if status in {"blocked", "unsupported"}:
            require(not installable,
                    f"compatibility {profile_item.get('id')} is {status} but installable; the OMP "
                    "client rejects the authority", errors)


def validate_aggregate_as_of(
    root: Path,
    release: Any,
    compatibility: dict[str, Any],
    qualification: dict[str, Any],
    errors: list[str],
) -> None:
    """The product qualification's date is an aggregate cutoff, never older than its evidence.

    A parent date that predates a receipt it incorporates reads as evidence that existed before
    it was observed, and the immutable hashes preserve the contradiction rather than catch it.
    """
    parent = qualification.get("as_of")
    require(isinstance(parent, str) and ISO_DATE_RE.fullmatch(parent) is not None,
            "qualification as_of must be an ISO date", errors)
    if not isinstance(parent, str):
        return
    composition = qualification.get("composition", {})
    children: list[tuple[str, str]] = []
    for key in ("external_installation_acceptance", "documented_route_acceptance"):
        section = composition.get(key, {})
        if not isinstance(section, dict):
            continue
        inline = section.get("as_of")
        if isinstance(inline, str):
            children.append((f"composition.{key}.as_of", inline))
        reference = section.get("repository_path")
        if isinstance(reference, str) and (root / reference).is_file():
            observed = load_json(root / reference).get("as_of")
            if isinstance(observed, str):
                children.append((reference, observed))
    for profile_item in compatibility.get("profiles", []):
        if not isinstance(profile_item, dict):
            continue
        receipt = profile_item.get("acceptance_receipt")
        url = receipt.get("url") if isinstance(receipt, dict) else None
        if not isinstance(url, str):
            continue
        path = root / "releases" / str(release) / "acceptance" / url.rsplit("/", 1)[-1]
        if not path.is_file():
            continue
        observed = load_json(path).get("as_of")
        if isinstance(observed, str):
            children.append((f"{profile_item.get('id')} acceptance receipt", observed))
    for label, observed in children:
        require(observed <= parent,
                f"qualification as_of {parent} is older than {label} ({observed})", errors)


def validate_native_rollback(receipt: dict[str, Any], label: str, errors: list[str]) -> None:
    """A rollback claim is the zero-direction first lineage or both directions through a named
    predecessor, and the rollback gate and the section's own status make the same claim."""
    rollback = receipt.get("rollback", {})
    gates = receipt.get("deterministic_gates", {})
    gate = gates.get("rollback") if isinstance(gates, dict) else None
    status = rollback.get("status") if isinstance(rollback, dict) else None
    if "not_applicable" in (gate, status):
        require(first_release_rollback(rollback) and gate == "not_applicable",
                f"{label}: rollback not_applicable requires a zero-direction first lineage", errors)
    elif "passed" in (gate, status):
        require(bidirectional_rollback(rollback) and gate == "passed",
                f"{label}: a passed rollback requires both directions through a named predecessor",
                errors)


NATIVE_DETERMINISTIC_GATES = (
    "protocol",
    "protocol_under_pool_pressure",
    "long_session",
    "persistence",
    "rollback",
    "state_security",
    "golden_equivalent",
    "benchmark_c1",
)


def validate_native_gates(
    receipt: dict[str, Any], label: str, errors: list[str], *, complete: bool
) -> None:
    """A qualified lane passed every deterministic gate it records, and each gate's evidence
    section agrees wherever it records its own status. Rollback alone may be the first-lineage
    not_applicable that validate_native_rollback admits. A complete receipt (every native
    component from v0.7.0) records each gate of the orchestrator's set with its section.
    """
    gates = receipt.get("deterministic_gates")
    if gates is None and not complete:
        return
    if not isinstance(gates, dict):
        errors.append(f"{label}: deterministic gates must be an object")
        return
    if complete:
        for gate in NATIVE_DETERMINISTIC_GATES:
            require(gate in gates and isinstance(receipt.get(gate), dict),
                    f"{label}: deterministic gate {gate} and its evidence section must be "
                    "recorded", errors)
    for gate, value in gates.items():
        if gate == "rollback" and value == "not_applicable":
            continue
        section = receipt.get(gate)
        recorded = section.get("status", "passed") if isinstance(section, dict) else "passed"
        require(value == "passed" and recorded == "passed",
                f"{label}: deterministic gate {gate} and its evidence section must pass", errors)


def validate_manifest_tag_prose(
    manifest: dict[str, Any],
    errors: list[str],
) -> None:
    """Public prose may only name component tags this manifest actually binds.

    Limitation and publication text is the operator's rollback and legacy reference. A tag
    inherited from an earlier release survives every hash check, because prose is not a
    component binding, and sends an operator to a package this release never published.
    """
    components = manifest.get("components", {})
    bound = {
        components.get("ninfer", {}).get("release_tag"),
        components.get("omp", {}).get("component_release_tag"),
        *(
            item.get("release_tag")
            for item in components.get("ninfer_variants", [])
            if isinstance(item, dict)
        ),
    }
    publication = manifest.get("publication", {})
    prose: list[str] = [
        text for text in manifest.get("limitations", []) if isinstance(text, str)
    ]
    if isinstance(publication, dict):
        prose += [
            text for text in publication.get("targets", []) if isinstance(text, str)
        ]
    for text in prose:
        for named in COMPONENT_TAG_RE.findall(text):
            require(named in bound,
                    f"manifest prose names component tag {named} which this release does not "
                    f"bind: {text!r}", errors)


def argument_value(arguments: list[Any], flag: str) -> Any:
    try:
        index = arguments.index(flag)
    except ValueError:
        return None
    return arguments[index + 1] if index + 1 < len(arguments) else None


def lane_template_errors(lane: dict) -> list[str]:
    """The release owns tuning; it cannot turn off the published contract or supply another
    config, identity, credential, file input or positional model behind the launcher's back."""
    if not isinstance(lane, dict):
        return ["RTX 5090 template must be an object"]
    errors: list[str] = []
    floors = {"container_memory_mib": 28 * 1024, "minimum_runtime_memory_mib": 30 * 1024,
              "minimum_disk_gib": 80}
    unknown = lane.keys() - (floors.keys() | {
        "arguments", "family", "model", "public_model_id", "display_name", "thinking_efforts",
        "effort_map", "maximum_output_tokens", "status_schema_version", "request_log_schema_version",
        "context_policy",
    })
    require(not unknown, f"RTX 5090 template has unsupported fields (swap is not permitted): "
            f"{', '.join(sorted(unknown))}", errors)
    args = lane.get("arguments")
    if not isinstance(args, list) or not all(isinstance(arg, str) and arg for arg in args):
        return ["RTX 5090 template arguments must be a nonempty string array"]
    required_flags = {"--vision", "--preserve-thinking", "--session-checkpoint-require-origin-auth",
                      "--session-checkpoint-autosave", "--session-checkpoint-pressure-save"}
    value_options = {"--max-context", "--context-capacity", "--host-cache-capacity", "--ple-placement",
                     "--memory-headroom", "--prefill-chunk", "--kv-dtype", "--linear-state-dtype",
                     "--max-concurrency", "--pending-timeout", "--spec", "--draft-tokens",
                     "--proposal-head", "--session-checkpoint-quota-mib",
                     "--session-checkpoint-staging-mib", "--gpu-keep-warm-ms"}
    seen = set()
    tokens = iter(args)
    for flag in tokens:
        if flag in seen or flag not in required_flags | value_options:
            return [f"RTX 5090 template has a duplicate or unsupported tuning argument: {flag}"]
        seen.add(flag)
        if flag in value_options:
            value = next(tokens, "")
            if not value or value.startswith("-"):
                return [f"RTX 5090 template {flag} needs a value"]
    require(required_flags <= seen, "RTX 5090 template must retain vision, thinking history, origin auth and durable saves", errors)
    for flag in ("--max-context", "--max-concurrency", "--draft-tokens", "--session-checkpoint-quota-mib",
                 "--session-checkpoint-staging-mib"):
        require(re.fullmatch(r"[1-9][0-9]*", argument_value(args, flag) or "") is not None,
                f"RTX 5090 template requires positive {flag}", errors)
    require(argument_value(args, "--spec") == "dflash2" and "--kv-dtype" in seen
            and "--host-cache-capacity" in seen, "RTX 5090 template must bind backend, KV and host context", errors)
    require(argument_value(args, "--ple-placement") == "host",
            "Qwen4 requires explicit Host PLE placement; a Disk fallback is not qualified", errors)
    require(lane.get("family") == "qwen4" and lane.get("public_model_id") == "q4-ninfer",
            "RTX 5090 template must name qwen4 and q4-ninfer", errors)
    component = lane.get("model")
    if isinstance(component, dict):
        url = f"{component.get('repository')}/resolve/{component.get('revision')}/{component.get('artifact_name')}"
        validate_model_component({**component, "artifact_url": url}, "template.model", errors, family="qwen4")
        require(component.get("repository") == "https://huggingface.co/neroued/Qwen4-35B-A3B-NInfer",
                "template.model must bind the Qwen4-35B-A3B repository", errors)
    else:
        errors.append("template.model must be a component")
    window = argument_value(args, "--max-context") or ""
    context_tokens = int(window) if len(window) <= 7 and window.isdecimal() else 0
    long_context = context_tokens > QWEN4_BASE_CONTEXT
    require(0 < context_tokens <= QWEN4_MAX_CONTEXT,
            "Qwen4 context must be in the pinned artifact's 1,048,576-token domain", errors)
    request_log_schema = QWEN4_LONG_CONTEXT_LOG_SCHEMA if long_context else 34
    require(type(lane.get("status_schema_version")) is int and lane["status_schema_version"] == 2
            and type(lane.get("request_log_schema_version")) is int
            and lane["request_log_schema_version"] == request_log_schema,
            f"Qwen4 requires status schema 2 and request log schema {request_log_schema} for this context", errors)
    if long_context:
        shape = (context_tokens, argument_value(args, "--kv-dtype"), argument_value(args, "--max-concurrency"))
        require(shape in {(262144, "fp8", "2"), (524288, "fp8", "1"), (1048576, "nvfp4", "1")},
                "Qwen4 request log schema 35 is classified only for the three RTX 5090 long-context shapes", errors)
    for key, minimum in {"maximum_output_tokens": 1, **floors}.items():
        require(type(lane.get(key)) is int and lane[key] >= minimum,
                f"RTX 5090 template requires {key} >= {minimum}", errors)
    if all(type(lane.get(key)) is int for key in ("container_memory_mib", "minimum_runtime_memory_mib")):
        require(lane["minimum_runtime_memory_mib"] - lane["container_memory_mib"] >= 2 * 1024,
                "RTX 5090 host budget requires at least 2 GiB outside the container", errors)
    require(lane.get("thinking_efforts") == ["minimal", "low", "high", "xhigh"]
            and lane.get("effort_map") == {"minimal": "none"},
            "Qwen4 template must expose off, low, high and xhigh", errors)
    require(isinstance(lane.get("display_name"), str) and bool(lane["display_name"]),
            "RTX 5090 template requires a model display name", errors)
    if long_context or "context_policy" in lane:
        try:
            context_budget(lane)
        except (ValueError, KeyError, TypeError) as error:
            errors.append(str(error))
    return errors


REQUIRED_TUNING_VALUES = (
    "--kv-capacity",
    "--prefill-chunk",
    "--kv-dtype",
    "--max-concurrency",
    "--spec",
    "--draft-tokens",
)
REQUIRED_SERVER_FLAGS = ("--lm-head-draft", "--vision", "--preserve-thinking")
NINFER_VARIANT_IDS = ("rtx3090-windows-native", "rtx4090-windows-native")
HISTORICAL_NINFER_RELEASE_TAG_RE = re.compile(
    r"^v(?:0\.2\.0|0\.3\.0|0\.4\.0|0\.4\.1|0\.4\.3|0\.4\.4|0\.4\.5|0\.5\.1|0\.6\.2|0\.6\.3|0\.6\.4"
    r"|0\.6\.5|0\.6\.6|0\.6\.7|0\.6\.8|0\.6\.9|0\.6\.10|0\.6\.11|0\.6\.12|0\.6\.13|0\.6\.14|0\.6\.15|0\.6\.16|0\.7\.0)-qwen38-5090-beta\.[1-9][0-9]*$"
)
CHECKSUM_REQUIRED_ASSET_FIELDS = (
    "package",
    "sbom",
    "installer",
    "controller",
    "gpu_owner_controller",
    "state_protection",
)
CHECKSUM_TRIGGER_ASSET_FIELDS = CHECKSUM_REQUIRED_ASSET_FIELDS[1:] + (
    "source_archive",
)
SHA256SUMS_ENTRY_RE = re.compile(r"^([0-9a-f]{64}) [ *](.+)$")
NATIVE_PACKAGE_STEM_RE = re.compile(
    r"^ninfer-rtx(3090|4090)-native-v([0-9]+\.[0-9]+\.[0-9]+)-beta\.([1-9][0-9]*)-"
)


def native_dependency_sbom_filename(package_name: str) -> str:
    return package_name.removesuffix(".tar.gz").removesuffix(".zip") + ".cdx.json"


def native_package_component_tag(package_name: Any) -> str | None:
    """The component tag a native-packager filename names, or None for an older scheme.

    Package stem `ninfer-rtx<lane>-native-v<version>-beta.<n>` publishes under component tag
    `v<version>-qwen38-<lane>-beta.<n>`; the earlier omp and zip schemes have no such pairing.
    """
    match = NATIVE_PACKAGE_STEM_RE.match(package_name) if isinstance(package_name, str) else None
    if match is None:
        return None
    lane, version, beta = match.groups()
    return f"v{version}-qwen38-{lane}-beta.{beta}"


def rebased_native_component(item: dict[str, Any]) -> bool:
    tag = item.get("release_tag")
    version = re.match(r"^v(\d+)\.(\d+)\.(\d+)-qwen38-(?:3090|4090)-",
                       tag if isinstance(tag, str) else "")
    return version is not None and tuple(map(int, version.groups())) >= (0, 7, 0)


def validate_dependency_sbom(item: dict[str, Any], prefix: str, errors: list[str]) -> None:
    """Native v0.7.0+ requires the separate dependency inventory; older sets remain valid."""
    if ("sbom_dependency_url" not in item and "sbom_dependency_sha256" not in item
            and not rebased_native_component(item)):
        return
    url = item.get("sbom_dependency_url")
    require_https(url, f"{prefix}.sbom_dependency_url", errors)
    require_sha(item.get("sbom_dependency_sha256"), f"{prefix}.sbom_dependency_sha256", errors)
    asset_prefix = (
        "https://github.com/alphastorm/ninfer/releases/download/"
        + str(item.get("release_tag")) + "/"
    )
    require(isinstance(url, str) and url.startswith(asset_prefix) and len(url) > len(asset_prefix),
            f"{prefix}.sbom_dependency_url must bind its component release", errors)
    package_name = item.get("package_name")
    require(isinstance(package_name, str) and isinstance(url, str)
            and url == asset_prefix + native_dependency_sbom_filename(package_name),
            f"{prefix}.sbom_dependency_url must use the canonical package-stem .cdx.json name",
            errors)


def validate_variant_checksums(
    root: Path,
    release: str,
    item: dict[str, Any],
    prefix: str,
    errors: list[str],
    *,
    checksums_path: Path | None = None,
) -> None:
    """The release's checked-in outer SHA256SUMS closes over every asset the row binds.

    `checksums_path` verifies a set that is not checked in yet (the binder's input) instead.
    """
    has_component_assets = any(
        item.get(f"{field}_url") is not None
        or item.get(f"{field}_sha256") is not None
        for field in CHECKSUM_TRIGGER_ASSET_FIELDS
    )
    if not has_component_assets:
        return

    required_assets: list[tuple[str, str, str]] = []
    for field in CHECKSUM_REQUIRED_ASSET_FIELDS:
        url = item.get(f"{field}_url")
        digest = item.get(f"{field}_sha256")
        if (
            isinstance(url, str)
            and isinstance(digest, str)
            and SHA256_RE.fullmatch(digest) is not None
        ):
            filename = Path(unquote(urlparse(url).path)).name
            if filename:
                required_assets.append((field, filename, digest))

    source_asset: tuple[str, str, str] | None = None
    source_url = item.get("source_archive_url")
    source_digest = item.get("source_archive_sha256")
    if (
        isinstance(source_url, str)
        and isinstance(source_digest, str)
        and SHA256_RE.fullmatch(source_digest) is not None
    ):
        source_filename = Path(unquote(urlparse(source_url).path)).name
        if source_filename:
            source_asset = ("source_archive", source_filename, source_digest)

    checksums_digest = item.get("checksums_sha256")
    require_sha(checksums_digest, f"{prefix}.checksums_sha256", errors)
    if checksums_path is None:
        checksums_path = (
            root
            / "releases"
            / release
            / "qualification"
            / f"{item.get('id')}.SHA256SUMS"
        )
    require(checksums_path.is_file(), f"{prefix} checksums file must exist", errors)
    if not checksums_path.is_file():
        return

    if isinstance(checksums_digest, str):
        require(
            sha256_file(checksums_path) == checksums_digest,
            f"{prefix}.checksums_sha256 must match the checksums file",
            errors,
        )

    entries: dict[str, list[str]] = {}
    try:
        lines = checksums_path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        errors.append(f"{prefix} checksums file: {error}")
        return
    for line_number, line in enumerate(lines, 1):
        if not line:
            continue
        match = SHA256SUMS_ENTRY_RE.fullmatch(line)
        if match is None:
            errors.append(
                f"{prefix} checksums file line {line_number} is not a SHA256SUMS entry"
            )
            continue
        entries.setdefault(match.group(2), []).append(match.group(1))

    for field, filename, expected_digest in required_assets:
        require(
            entries.get(filename) == [expected_digest],
            f"{prefix} checksums entry {filename} must match {field}_sha256",
            errors,
        )
    # A native-packager set always lists the bound source archive. Earlier-scheme sets are
    # checked when they list it: the first RTX 4090 component published its source beside its set.
    package_url = item.get("package_url")
    package_name = (Path(unquote(urlparse(package_url).path)).name
                    if isinstance(package_url, str) else None)
    if source_asset is not None and (
        source_asset[1] in entries or native_package_component_tag(package_name) is not None
    ):
        field, filename, expected_digest = source_asset
        require(
            entries.get(filename) == [expected_digest],
            f"{prefix} checksums entry {filename} must match {field}_sha256",
            errors,
        )
    dependency_url = item.get("sbom_dependency_url")
    if isinstance(dependency_url, str):
        filename = Path(unquote(urlparse(dependency_url).path)).name
        if filename in entries or rebased_native_component(item):
            require(
                entries.get(filename) == [item.get("sbom_dependency_sha256")],
                f"{prefix} checksums entry {filename} must match sbom_dependency_sha256",
                errors,
            )


def validate_ninfer_variants(
    root: Path,
    release: str,
    variants: Any,
    compatibility: dict[str, Any],
    model_sha256: Any,
    errors: list[str],
    *,
    allow_pending: bool = False,
    incoming_checksums: dict[str, Path] | None = None,
    incoming_quality_screens: dict[str, Path] | None = None,
    incoming_t1_parities: dict[str, Path] | None = None,
    incoming_identity_proofs: dict[str, Path] | None = None,
    incoming_fits: dict[str, Path] | None = None,
    incoming_profiles: dict[str, dict[str, bytes]] | None = None,
) -> None:
    """Native runtime rows, their checksum closure, and the lane receipts they bind.

    `incoming_checksums` maps a variant id to an outer SHA256SUMS that is not checked in yet:
    the binder verifies its input before it writes the release tree.
    """
    require(isinstance(variants, list), "components.ninfer_variants must be an array", errors)
    if not isinstance(variants, list):
        return
    ids = [item.get("id") for item in variants if isinstance(item, dict)]
    require(len(ids) == len(variants), "NInfer runtime variant must be an object", errors)
    require(ids == [item for item in NINFER_VARIANT_IDS if item in ids],
            "NInfer runtime variants must use the closed set in canonical order", errors)
    require(len(ids) == len(set(ids)), "NInfer runtime variants are duplicated", errors)
    compatibility_ids = [
        item.get("id")
        for item in compatibility.get("runtime_variants", [])
        if isinstance(item, dict)
    ]
    require(ids == compatibility_ids,
            "manifest and compatibility runtime variant sets must match", errors)
    for item in variants:
        if not isinstance(item, dict):
            continue
        variant_id = item.get("id", "<unknown>")
        prefix = f"components.ninfer_variants.{variant_id}"
        if variant_id not in NINFER_VARIANT_IDS:
            continue  # The closed-set error above is the verdict, not a regex lookup failure.
        status = item.get("status")
        require(status in {"qualified", "preview"},
                f"{prefix}.status must be qualified or preview", errors)
        require(item.get("installable") is (status == "qualified"),
                f"{prefix}.installable must match status", errors)
        compatibility_item = next(
            (candidate for candidate in compatibility.get("runtime_variants", [])
             if isinstance(candidate, dict) and candidate.get("id") == variant_id),
            {},
        )
        require(compatibility_item.get("status") == status,
                f"{prefix}.status must match compatibility", errors)
        require(compatibility_item.get("installable") is item.get("installable"),
                f"{prefix}.installable must match compatibility", errors)
        if "build_profile" in item or "build_profile" in compatibility_item:
            profile = item.get("build_profile")
            require(isinstance(profile, str) and bool(profile) and profile == profile.strip(),
                    f"{prefix}.build_profile must record the selected package profile", errors)
            require(compatibility_item.get("build_profile") == profile,
                    f"{prefix}.build_profile must match compatibility", errors)
        require(item.get("repository") == "https://github.com/alphastorm/ninfer",
                f"{prefix}.repository must be the public NInfer repository", errors)
        require_git_sha(item.get("source_commit"), f"{prefix}.source_commit", errors)
        validate_dependency_sbom(item, prefix, errors)
        for field in (
            "source_archive_sha256",
            "sbom_sha256",
            "installer_sha256",
            "controller_sha256",
            "gpu_owner_controller_sha256",
            "state_protection_sha256",
            "server_binary_sha256",
            "configuration_sha256",
        ):
            require_sha(item.get(field), f"{prefix}.{field}", errors, nullable=allow_pending)
        require_sha(item.get("package_sha256"), f"{prefix}.package_sha256", errors)
        require_sha(item.get("model_artifact_sha256"),
                    f"{prefix}.model_artifact_sha256", errors)
        require(item.get("model_artifact_sha256") == model_sha256,
                f"{prefix}.model_artifact_sha256 must match the effective native model", errors)
        require(isinstance(item.get("package_bytes"), int) and item["package_bytes"] > 0,
                f"{prefix}.package_bytes must be positive", errors)
        require(isinstance(item.get("maximum_context_tokens"), int)
                and item["maximum_context_tokens"] > 0,
                f"{prefix}.maximum_context_tokens must be positive", errors)
        if (product_version(release) or (0, 0, 0)) >= QUALITY_SCREEN_FROM:
            require(compatibility_item.get("maximum_context_tokens") == item.get("maximum_context_tokens"),
                    f"{prefix}.maximum_context_tokens must match compatibility", errors)
        # Unchanged components retain the existing carry-by-identity admission.
        # A changed candidate cannot use that path to omit its packaged policy.
        carried_native = unchanged_native_variant(
            item, predecessor_native_variant(root, release, variant_id))
        if (product_version(release) or (0, 0, 0)) >= (0, 16, 0):
            require(compatibility_item.get("runtime_shape") == item.get("runtime_shape"),
                    f"{prefix}.runtime_shape must match compatibility", errors)
        release_tag = item.get("release_tag")
        tag_pattern, package_pattern = runtime_variant_patterns(release, variant_id)
        require(isinstance(release_tag, str)
                and tag_pattern.fullmatch(release_tag) is not None,
                f"{prefix}.release_tag is invalid", errors)
        asset_prefix = (
            "https://github.com/alphastorm/ninfer/releases/download/"
            + str(release_tag)
            + "/"
        )
        for field in (
            "source_archive_url",
            "package_url",
            "sbom_url",
            "installer_url",
            "controller_url",
            "gpu_owner_controller_url",
            "state_protection_url",
        ):
            require_https(item.get(field), f"{prefix}.{field}", errors,
                          nullable=allow_pending)
            if item.get(field) is not None:
                require(isinstance(item.get(field), str) and item[field].startswith(asset_prefix),
                        f"{prefix}.{field} must bind its component release", errors)

        package_url = item.get("package_url")
        package_name = item.get("package_name")
        if package_name is None and isinstance(package_url, str):
            package_name = Path(urlparse(package_url).path).name
        require(isinstance(package_name, str)
                and package_pattern.fullmatch(package_name) is not None,
                f"{prefix}.package_name is invalid", errors)
        if isinstance(package_url, str) and isinstance(package_name, str):
            require(package_url == asset_prefix + package_name,
                    f"{prefix}.package_url must bind the exact package name", errors)
        named_tag = native_package_component_tag(package_name)
        require(named_tag is None or release_tag == named_tag,
                f"{prefix}.release_tag must name the package version and beta ({named_tag})",
                errors)

        if ga_release(release):
            validate_variant_checksums(root, release, item, prefix, errors,
                                       checksums_path=(incoming_checksums or {}).get(variant_id))

        qualification = item.get("qualification", {})
        require(isinstance(qualification, dict), f"{prefix}.qualification must be an object", errors)
        summary = qualification.get("summary") if isinstance(qualification, dict) else None
        require(isinstance(summary, str), f"{prefix}.qualification.summary must be a path", errors)
        release_root = (root / "releases" / release).resolve()
        if isinstance(summary, str) and summary.startswith(("docs/", "releases/")):
            summary_path = (root / summary).resolve()
        else:
            summary_path = (release_root / str(summary)).resolve()
        require(summary_path.is_relative_to(root.resolve()),
                f"{prefix}.qualification summary must stay inside the repository", errors)
        if not allow_pending:
            require(summary_path.is_relative_to(release_root),
                    f"{prefix}.qualification summary must stay inside the release", errors)
        require(summary_path.is_file(), f"{prefix}.qualification summary must exist", errors)
        require_sha(qualification.get("sha256"), f"{prefix}.qualification.sha256", errors)
        if summary_path.is_file() and isinstance(qualification.get("sha256"), str):
            require(sha256_file(summary_path) == qualification.get("sha256"),
                    f"{prefix}.qualification SHA-256 must match receipt bytes", errors)
        public_url = qualification.get("public_url")
        if public_url is None:
            require(allow_pending,
                    f"{prefix}.qualification.public_url must bind published evidence", errors)
        elif summary_path.is_relative_to(root.resolve()):
            require_product_raw_url(
                public_url,
                f"{prefix}.qualification.public_url",
                summary_path.relative_to(root.resolve()).as_posix(),
                errors,
            )
        receipt = load_json(summary_path) if summary_path.is_file() else {}
        candidate_configuration = None
        if "runtime_shape" in item:
            require(receipt.get("runtime_shape") == item["runtime_shape"],
                    f"{prefix} qualification runtime_shape must match the variant", errors)
        if ((product_version(release) or (0, 0, 0)) >= (0, 16, 0)
                and (not carried_native or "server_config" in qualification or "release_spec" in qualification)):
            candidate_configuration = native_profile(root, release, item, errors,
                                                     (incoming_profiles or {}).get(variant_id))
            if candidate_configuration is not None:
                observed = receipt.get("configuration", {})
                fields = (*NATIVE_RECEIPT_POLICY_FIELDS,
                          *(("pending_timeout_ms",) if isinstance(observed, dict)
                            and "pending_timeout_ms" in observed else ()))
                for field in fields:
                    expected = candidate_configuration[field]
                    require(isinstance(observed, dict) and type(observed.get(field)) is type(expected)
                            and observed.get(field) == expected,
                            f"{prefix} qualification configuration.{field} must match candidate policy", errors)
        validate_native_quality(
            root, release, item, errors,
            incoming_screen=(incoming_quality_screens or {}).get(variant_id),
            incoming_parity=(incoming_t1_parities or {}).get(variant_id),
            incoming_identity_proof=(incoming_identity_proofs or {}).get(variant_id),
            incoming_fit=(incoming_fits or {}).get(variant_id),
            incoming_profile=(incoming_profiles or {}).get(variant_id),
        )
        # The RTX 3090 parity lineage and every mainline native lane qualify through an
        # orchestrator summary; the RTX 4090 durable lineage through its beta receipt.
        native_receipt = (
            receipt.get("artifact_type") == "ninfer_native_qualification_summary"
            and receipt.get("lane") == variant_id.split("-")[0]
        )
        parity_receipt = native_receipt or (
            variant_id == "rtx3090-windows-native"
            and receipt.get("artifact_type") == "ninfer_rtx3090_qualification_summary"
        )
        if status == "qualified":
            if parity_receipt:
                require(receipt.get("status") == "passed",
                        f"{prefix} parity qualification must pass", errors)
            else:
                require(receipt.get("status") == "passed"
                        and (receipt.get("beta_qualified") is True
                             or receipt.get("qualification_class") == "public-release-qualification"),
                        f"{prefix} qualification must pass beta support", errors)
        else:
            require(receipt.get("status") == "incomplete"
                    and receipt.get("beta_qualified") is False
                    and receipt.get("installable") is False,
                    f"{prefix} preview qualification must remain incomplete", errors)
            require(isinstance(receipt.get("deferred_gates"), list)
                    and len(receipt["deferred_gates"]) > 0,
                    f"{prefix} preview qualification must enumerate deferred gates", errors)
        rebased = rebased_native_component(item)
        validate_native_rollback(receipt, prefix, errors)
        if status == "qualified":
            validate_native_gates(receipt, prefix, errors, complete=rebased)
            if rebased:
                errors.extend(f"{prefix}: {error}"
                              for error in native_protocol_qualification_errors(
                                  receipt, candidate_configuration,
                                  candidate_build_profile=item.get("build_profile")))
        identity = receipt.get("identity", {})
        if "build_profile" in item:
            observed_profile = receipt.get("build_profile") if native_receipt else identity.get("build_profile")
            require(observed_profile == item["build_profile"],
                    f"{prefix} qualification build_profile must match the selected package profile", errors)
        package = receipt.get("package", {})
        require(package.get("filename") == package_name,
                f"{prefix} qualification package name must match", errors)
        require(package.get("sha256") == item.get("package_sha256"),
                f"{prefix} qualification package must match", errors)
        require(package.get("bytes") == item.get("package_bytes"),
                f"{prefix} qualification package size must match", errors)
        if parity_receipt:
            require(receipt.get("source_commit") == item.get("source_commit"),
                    f"{prefix} qualification source must match", errors)
            if native_receipt:
                require(receipt.get("server_binary_sha256") == item.get("server_binary_sha256"),
                        f"{prefix} qualification server must match", errors)
                require(receipt.get("configuration_sha256") == item.get("configuration_sha256"),
                        f"{prefix} qualification configuration must match", errors)
                support = receipt.get("support_assets", {})
                for field in ("installer_sha256", "controller_sha256",
                              "gpu_owner_controller_sha256", "state_protection_sha256"):
                    require(support.get(field) == item.get(field),
                            f"{prefix} qualification {field} must match", errors)
                require(receipt.get("model_sha256") == item.get("model_artifact_sha256"),
                        f"{prefix} qualification model must match the variant", errors)
        else:
            require(identity.get("source_commit") == item.get("source_commit"),
                    f"{prefix} qualification source must match", errors)
            require(identity.get("server_binary_sha256") == item.get("server_binary_sha256"),
                    f"{prefix} qualification server must match", errors)
            require(identity.get("configuration_sha256") == item.get("configuration_sha256"),
                    f"{prefix} qualification configuration must match", errors)
            require(identity.get("model_artifact_sha256") == item.get("model_artifact_sha256"),
                    f"{prefix} qualification model must match the variant", errors)
            for field in (
                "sbom_sha256",
                "installer_sha256",
                "controller_sha256",
                "gpu_owner_controller_sha256",
                "state_protection_sha256",
            ):
                require(package.get(field) == item.get(field),
                        f"{prefix} qualification {field} must match", errors)
            # Receipts staged before the v0.7.0 orchestrator do not record these two pins.
            for field, pin in (("dependency_sbom_sha256", "sbom_dependency_sha256"),
                               ("outer_checksums_sha256", "checksums_sha256")):
                if field in package or rebased:
                    require(package.get(field) == item.get(pin),
                            f"{prefix} qualification {field} must match", errors)


QUALITY_SCREEN_FROM = (0, 15, 0)
T1_CASE_IDS_SHA256 = "62a35145affbfce4b86aed94f7c3f3b8ad7ad6c372bba71af67c379ad34024b9"
T1_COMPARISON_METHOD = "retained-output-bytes"
NATIVE_IDENTITY_FIELDS = ("server_binary_sha256", "configuration_sha256", "model_artifact_sha256")
FIT_FIELDS = ("device_state_slots", "admission_headroom_mib", "draft_mlp_device_format",
              "token_embedding_residency")


def native_profile(root: Path, release: str, variant: dict[str, Any], errors: list[str],
                   incoming: dict[str, bytes] | None = None) -> dict[str, Any] | None:
    """Read the hash-bound packaged spec/config; a receipt's authored shape is not authority."""
    label = f"{variant.get('id')}.qualification"
    metadata = {}
    for field, filename in (("release_spec", "release-spec.json"), ("server_config", "server-config.json")):
        reference = variant.get("qualification", {}).get(field)
        if not isinstance(reference, dict) or set(reference) != {"path", "sha256"}:
            errors.append(f"{label}.{field} must bind packaged path and sha256")
            continue
        relative = reference.get("path")
        path = (root / relative).resolve() if isinstance(relative, str) else root.resolve()
        if not isinstance(relative, str) or not path.is_relative_to((root / "releases" / release).resolve()):
            errors.append(f"{label}.{field}.path must stay inside release")
            continue
        data = incoming.get(filename) if incoming is not None else (path.read_bytes() if path.is_file() else None)
        if data is None or hashlib.sha256(data).hexdigest() != reference.get("sha256"):
            errors.append(f"{label}.{field} SHA-256 must match packaged bytes")
            continue
        try:
            value = json.loads(data)
        except (ValueError, UnicodeError):
            value = None
        if not isinstance(value, dict):
            errors.append(f"{label}.{field} must be an object")
            continue
        metadata[field] = value
    if set(metadata) != {"release_spec", "server_config"}:
        return None
    require(variant["qualification"]["server_config"]["sha256"] == variant.get("configuration_sha256"),
            f"{label}.server_config must match candidate configuration_sha256", errors)
    spec = metadata["release_spec"]
    require(spec.get("lane") == variant.get("id", "").split("-")[0],
            f"{label}.release_spec lane must match the candidate", errors)
    require(spec.get("runtime_shape") == variant.get("runtime_shape"),
            f"{label}.release_spec runtime_shape must match the candidate", errors)
    try:
        if "build_profile" in variant or "build_profiles" in spec:
            profile = native_build_profile(spec, variant.get("build_profile"))
            if spec.get("build_profile") != profile:
                raise ValueError("packaged release-spec build_profile must match the selected package profile")
        configuration = native_runtime_configuration(spec, metadata["server_config"])
    except ValueError as error:
        errors.append(f"{label}: {error}")
        return None
    require(configuration["max_context"] == variant.get("maximum_context_tokens"),
            f"{label} candidate configuration must match the advertised context ceiling", errors)
    return configuration


def validate_native_public_install_identity(install: Any, variant: dict[str, Any],
                                            errors: list[str]) -> None:
    """Bind the nested install's observed bytes, not the composer's authored runtime row."""
    label = f"{variant['id']} nested public-install"
    if not isinstance(install, dict):
        errors.append(f"{label} observations are missing")
        return
    package = install.get("integrity", {}).get("assets", {}).get("package", {})
    installed = install.get("installed", {})
    for field, observed, expected in (
        ("package.sha256", package.get("sha256"), variant.get("package_sha256")),
        ("package.bytes", package.get("bytes"), variant.get("package_bytes")),
        ("server_binary_sha256", installed.get("server_binary_sha256"), variant.get("server_binary_sha256")),
        ("configuration_sha256", installed.get("configuration_sha256"), variant.get("configuration_sha256")),
    ):
        require(expected is not None and observed == expected, f"{label} {field} must match candidate", errors)
    installer = install.get("install", {})
    if "package_sha256" in installer:
        require(installer["package_sha256"] == variant.get("package_sha256"),
                f"{label} installer package_sha256 must match candidate", errors)


def validate_native_route_policy(root: Path, release: str, manifest: dict[str, Any],
                                 qualification: dict[str, Any], errors: list[str]) -> None:
    """Ready P16 routes must bind the actual native policy and separate C2 probe evidence."""
    if (product_version(release) or (0, 0, 0)) < (0, 16, 0):
        return
    reference = qualification.get("composition", {}).get("external_installation_acceptance", {})
    composed_path = bound_file(root, reference.get("repository_path"))
    if composed_path is None or sha256_file(composed_path) != reference.get("sha256"):
        errors.append("native route policy requires hash-bound composed external installation evidence")
        return
    composed = load_json(composed_path)
    waived = composed_native_waivers(root, release, qualification, composed, errors)
    for variant in manifest.get("components", {}).get("ninfer_variants", []):
        lane = variant["id"].split("-")[0]
        if lane + "-native" in waived:
            campaign = waived[lane + "-native"]
            configuration = native_profile(root, release, variant, errors)
            require(configuration is not None
                    and matches_native_configuration(campaign.get("runtime_configuration"), configuration),
                    f"{lane} waived campaign must retain the exact authenticated candidate configuration", errors)
            if configuration is not None:
                errors.extend(f"{lane} waived campaign: {error}" for error in native_probe_acceptance_errors(
                    configuration, campaign.get("probe_acceptance"), variant,
                    manifest["components"]["omp"]["binary_sha256"],
                    waived_failed_compaction=campaign.get("failed_phase") == "native-probes"))
            continue
        label = f"{lane} public-install acceptance"
        ref = composed.get("evidence", {}).get(f"{lane}_public_install", {})
        path = bound_file(root, ref.get("repository_path"))
        if (path is None or not path.is_relative_to((root / "releases" / release / "acceptance").resolve())
                or sha256_file(path) != ref.get("sha256")):
            errors.append(f"{label} must bind checked-in receipt bytes inside release acceptance")
            continue
        receipt = load_json(path)
        require(receipt.get("status") == "passed" and receipt.get("release") == release
                and receipt.get("lane") == variant["id"],
                f"{label} must pass for this release and lane", errors)
        structured = receipt.get("observations", {}).get("structured_client", {})
        try:
            pins.require_observation(structured, None, label)
        except (TypeError, ValueError) as error:
            errors.append(str(error))
        if (product_version(release) or (0, 0, 0)) >= (0, 18, 0):
            candidate = frozen_product_candidate(root, release, qualification, errors)
            omp = manifest["components"]["omp"]
            validate_native_acceptance_subject(receipt, release, candidate, omp, label, errors)
            install = receipt.get("observations", {}).get("public_install", {})
            source = install.get("source", {})
            require(source.get("product_release") == release,
                    f"{label} source.product_release must match this release", errors)
            require(candidate is not None and source.get("candidate_commit") == candidate,
                    f"{label} source.candidate_commit must match the frozen product subject", errors)
            validate_observed_native_client(install.get("client"), omp, f"{label} nested install", errors)
            require(structured.get("omp_version") == f"omp/{omp.get('distribution_version')}",
                    f"{label} structured_client.omp_version must match the observed stock client", errors)
            validate_native_installed_record(receipt.get("installed"), variant, label, errors)
            validate_native_installed_record(install.get("installed"), variant,
                                             f"{label} nested install", errors)
        validate_native_public_install_identity(
            receipt.get("observations", {}).get("public_install"), variant, errors)
        runtime = receipt.get("runtime", {})
        for field, expected in (("package_sha256", variant.get("package_sha256")),
                                ("binary_sha256", variant.get("server_binary_sha256")),
                                ("configuration_sha256", variant.get("configuration_sha256")),
                                ("model_sha256", variant.get("model_artifact_sha256")),
                                ("build_profile", variant.get("build_profile")),
                                ("runtime_shape", variant.get("runtime_shape"))):
            require(runtime.get(field) == expected, f"{label} runtime.{field} must match candidate", errors)
        configuration = native_profile(root, release, variant, errors)
        require(configuration is not None and matches_native_configuration(runtime.get("configuration"), configuration),
                f"{label} must bind the exact authenticated candidate configuration", errors)
        if configuration is not None:
            errors.extend(f"{label}: {error}" for error in native_probe_acceptance_errors(
                configuration, receipt.get("probe_acceptance"), variant,
                manifest["components"]["omp"]["binary_sha256"]))


def product_version(release: str) -> tuple[int, int, int] | None:
    match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)(?:-[0-9A-Za-z.-]+)?", release)
    return tuple(map(int, match.groups())) if match else None


def predecessor_manifest(root: Path, release: str) -> dict[str, Any] | None:
    """The latest ready GA manifest owns the predecessor, never a held candidate.

    Published releases retain status=ready and publication.authorized=false;
    authorization and component publication do not publish a product candidate.
    """
    current = product_version(release)
    candidates = []
    for path in (root / "releases").glob("*/manifest.json"):
        version = product_version(path.parent.name)
        if not ga_release(path.parent.name) or version is None or current is None or version >= current:
            continue
        manifest = load_json(path)
        if manifest.get("status") == "ready":
            candidates.append((version, manifest))
    return max(candidates, key=lambda row: row[0])[1] if candidates else None


def predecessor_native_variant(root: Path, release: str, variant_id: str) -> dict[str, Any] | None:
    predecessor = predecessor_manifest(root, release)
    return next((row for row in (predecessor or {}).get("components", {}).get("ninfer_variants", [])
                 if isinstance(row, dict) and row.get("id") == variant_id), None)


MODEL_CHANGE_PLAN_ID = "rtx5090-model-change-plan"
MODEL_CHANGE_FILES = {role: f"rtx5090-model-change-{role}.json" for role in ("plan", "custody", "card")}


def requires_model_change(manifest: dict, previous: dict | None) -> bool:
    """Use the frozen comparison gate for a Qwen4 model or long-context configuration change."""
    def model_identity(subject: dict) -> tuple:
        return (subject.get("runtime_identity", {}).get("public_model_id"),
                subject["components"]["model"]["artifact_sha256"])

    if "-qwen4-5090-" not in str(manifest["components"]["ninfer"].get("release_tag")):
        return False
    if "spec_cost_table" in manifest or "spec_cost_table" in (previous or {}):
        return True
    if previous is None or model_identity(manifest) != model_identity(previous):
        return True
    current, old = manifest["runtime_identity"], previous["runtime_identity"]
    return ((uses_qwen4_long_context(current) or uses_qwen4_long_context(old))
            and current.get("configuration_sha256") != old.get("configuration_sha256"))


def bound_model_change(root: Path, release: str, qualification: dict,
                       read: Callable[[Path], bytes] = Path.read_bytes) -> dict[str, bytes]:
    """Read the release-local proof by its exact path and byte pins."""
    gates = qualification.get("observed_gates", {})
    result = {}
    for role, name in MODEL_CHANGE_FILES.items():
        reference = f"releases/{release}/qualification/{name}"
        edge = gates.get(f"rtx5090_model_change_{role}")
        path = root / reference
        if not (isinstance(edge, dict) and edge.get("repository_path") == reference
                and path.resolve().is_relative_to(root.resolve()) and path.is_file()):
            raise ValueError(f"RTX 5090 model-change requires a bound comparison plan, custody and card ({role} missing)")
        data = read(path)
        if hashlib.sha256(data).hexdigest() != edge.get("sha256"):
            raise ValueError(f"RTX 5090 model-change {role} SHA-256 must match its bound file")
        result[role] = data
    return result


def check_model_change(root: Path, manifest: dict, previous: dict, product_plan: dict,
                       proof: dict[str, bytes], read: Callable[[Path], bytes] = Path.read_bytes, *,
                       candidate_pin: pins.ReleasePin | None = None) -> None:
    """Match the producer's public card and seal to independent release authorities."""
    from model_change_qualification import (EXECUTOR, IDS, JOBS, ROLES, RULE, SCORERS, SUBSET, check,
                                             comparison_subjects_differ, quality)

    def sha(role: str) -> str:
        return hashlib.sha256(proof[role]).hexdigest()

    def is_sha(value: Any) -> bool:
        return isinstance(value, str) and SHA256_RE.fullmatch(value) is not None

    def hashes(value: dict, keys) -> bool:
        return value.keys() == keys and all(map(is_sha, value.values()))

    def subject(document: dict, pin: pins.ReleasePin | None) -> dict:
        engine, model = (document["components"][kind] for kind in ("ninfer", "model"))
        runtime = document["runtime_identity"]
        profile = (root / "releases" / document["release"] / "profiles"
                   / Path(document["product"]["profile"]).name)
        check(profile.resolve().is_relative_to(root.resolve()), "deployment profile escapes the repository")
        check(engine["oci_reference"].endswith("@" + engine["oci_manifest_digest"]),
              "measured image must be the digest-pinned release image")
        if pin:
            projected = json.loads(read(profile))
            check(projected["server"].get("spec_cost_table") == pin.binding["table"]
                  and configuration_identity(projected) == runtime["configuration_sha256"],
                  "pinned comparison profile must launch its exact release asset")
        return {"model_id": runtime["public_model_id"], "model_artifact_sha256": model["artifact_sha256"],
                "source_commit": engine["source_commit"], "binary_sha256": engine["server_binary_sha256"],
                "config_sha256": runtime["configuration_sha256"], "image_reference": engine["oci_reference"],
                "profile_sha256": hashlib.sha256(read(profile)).hexdigest(),
                **pins.subject_pin(pin.binding if pin else None)}

    plan, custody, card = (json.loads(proof[role]) for role in MODEL_CHANGE_FILES)
    check(isinstance(card, dict) and card.get("artifact_type") == "omp_ninfer_model_change_card"
          and card.get("phase") == "release-qualification" and card.get("verdict") == "pass"
          and card.get("comparison_passed") is True,
          "RTX 5090 model-change requires a passing release-qualification card")
    release, predecessor = manifest["release"], previous["release"]
    plan_sha = sha("plan")
    frozen = [row for row in product_plan["decisions"] if row.get("id") == MODEL_CHANGE_PLAN_ID]
    check(product_plan["release"] == release and product_plan["predecessor"] == predecessor
          and frozen == [{"id": MODEL_CHANGE_PLAN_ID, "kind": "scope", "sha256": plan_sha}],
          "RTX 5090 model-change requires the frozen comparison plan digest in the product plan")
    identities = {"schema_version": 1, "release": release, "predecessor_release": predecessor,
                  "lane": "rtx5090", "phase": "release-qualification", "rule": RULE}
    check(plan["mode"] == "model-change" and all(plan[key] == expected for key, expected in identities.items())
          and plan["predecessor_manifest_sha256"] == hashlib.sha256(
              read(root / "releases" / predecessor / "manifest.json")).hexdigest(),
          "RTX 5090 model-change comparison plan differs from the release or ready predecessor")
    prior_pin = pins.release_pin(root, previous, read)
    current_pin = candidate_pin or pins.release_pin(root, manifest, read)
    for pin in (prior_pin, current_pin):
        check(pin is None or pin.binding["hardware_id_sha256"] == plan["hardware_id_sha256"],
              "spec cost capture independently bound GPU differs from frozen comparison custody")
    subjects = {"incumbent": subject(previous, prior_pin), "candidate": subject(manifest, current_pin)}
    check(plan["subjects"] == card["subjects"] == subjects
          and comparison_subjects_differ(subjects["incumbent"], subjects["candidate"]),
          "RTX 5090 model-change model, image, binary or deployment profile differs from the release")
    tools = {"model_change_qualification.py", "quality_screen.py", "redaction_screen.py", "speed_gate.py"}
    if prior_pin or current_pin:
        tools.add("spec_cost_pins.py")
    check(all(is_sha(plan[key]) for key in ("founder_decision_sha256", "hardware_id_sha256", "screen_inputs_sha256"))
          and hashes(plan["prompts_sha256"], IDS.keys()) and hashes(plan["scorers_sha256"], SCORERS)
          and hashes(plan["tools_sha256"], tools),
          "RTX 5090 model-change comparison plan lacks the frozen decision, inputs or tooling")
    check(all(card[key] == expected for key, expected in identities.items())
          and all(card[key] == plan[key] for key in ("founder_decision_sha256", "hardware_id_sha256",
                                                    "tools_sha256", "scorers_sha256", "prompts_sha256"))
          and card["plan_sha256"] == plan_sha and card["executor"] == EXECUTOR,
          "RTX 5090 model-change card differs from the frozen comparison plan")
    captures = card["captures"]
    capture_hashes = {"receipt_sha256", "server_sha256"}
    check(captures.keys() == {job for job, _, _ in JOBS}, "RTX 5090 model-change requires all eight captures")
    custody_captures = {}
    memberships = {kind: quality.prompt_membership(ids) for kind, ids in IDS.items()}
    for job, arm, kind in JOBS:
        capture = captures[job]
        pin = prior_pin if arm == "A" else current_pin
        pins.require_observation(capture, pin.digest if pin else None, job)
        edges = {key: capture[key] for key in capture_hashes}
        check(hashes(edges, capture_hashes)
              and hashes(capture["files_sha256"], {"responses.jsonl", "scores.json", "manifest.json"})
              and is_sha(capture["request_suite_sha256"]) and capture["prompt_membership"] == memberships[kind],
              f"RTX 5090 model-change capture {job} has invalid hashes or prompt membership")
        custody_captures[job] = {**edges, "hardware_id_sha256": plan["hardware_id_sha256"]}
    check(card["custody_sha256"] == sha("custody")
          and custody == {"schema_version": 1, "plan_sha256": plan_sha, "captures": custody_captures},
          "RTX 5090 model-change independently recorded GPU custody differs from the captures")
    check(card["new_secret_leaks"] == dict.fromkeys(("B_screen", "B_determinism", "B1", "B2"), {})
          and card["within_arm_mismatches"] == dict.fromkeys(("A_determinism", "B_determinism", "A3", "B2"), []),
          "RTX 5090 model-change has a new secret leak or a within-model determinism failure")
    speed = card["speed"]
    for rows, expected_keys in (
        (card["quality"]["primary"], quality.PREREGISTRATION["primary"].keys()),
        (card["protected_categories"], {"regression-contract", "structured-output", "tool-evaluable", "redaction-control"}),
        (speed["ttft_ms_by_case"], set(ROLES)),
        ({"wall": speed["wall"]}, {"wall"}),
    ):
        check(rows.keys() == expected_keys and all(
            row["status"] in ("pass", "fail") and isinstance(row["disposition"], str) and row["disposition"].strip()
            for row in rows.values()), "RTX 5090 model-change requires all reporting rows and their written dispositions")
    check(is_sha(card["measurement_sha256"]), "RTX 5090 model-change card lacks its measurement digest")
    seal, candidate = card.get("candidate_seal"), subjects["candidate"]
    check(isinstance(seal, dict) and seal.get("sealed") is True and seal.get("determinism_mismatches") == []
          and seal.get("plan_sha256") == plan_sha
          and seal.get("model_sha256") == candidate["model_artifact_sha256"]
          and all(seal.get(key) == candidate[key] for key in ("binary_sha256", "profile_sha256", "image_reference"))
          and seal.get("quality_tool_sha256") == plan["tools_sha256"]["quality_screen.py"]
          and seal.get("scorers_sha256") == plan["scorers_sha256"]
          and hashes(seal.get("outputs_sha256", {}), set(SUBSET) | set(ROLES)),
          "RTX 5090 model-change requires a candidate seal matching the measured release")
    pins.require_observation(seal, current_pin.digest if current_pin else None, "candidate seal")
    check({key: seal[key] for key in pins.PIN_FIELDS & seal.keys()} ==
          pins.subject_pin(current_pin.binding if current_pin else None), "candidate seal pin differs from release")
    for kind in ("screen", "determinism"):
        expected = {**captures[f"B_{kind}"], "passed": True, "complete": True, "errors": 0,
                    "reasoning": EXECUTOR["reasoning_level"], "temperature": EXECUTOR["sampling"]["temperature"],
                    "release_profile_sha256": candidate["profile_sha256"],
                    "runtime_identity": {key: candidate[key] for key in ("binary_sha256", "model_artifact_sha256")}}
        check(seal.get(kind + "_identity") == expected
              and seal.get(kind + "_prompts_sha256") == plan["prompts_sha256"][kind],
              f"RTX 5090 model-change seal differs from the candidate {kind} capture")


def validate_release_identity_snapshots(
    root: Path, release: str, manifest: dict[str, Any], errors: list[str],
) -> None:
    """P16 onward binds the promoted profile snapshots and the whole runtime source cut."""
    if (product_version(release) or (0, 0, 0)) < (0, 16, 0):
        return
    # A draft intentionally keeps the root profiles on the published predecessor. Once cut,
    # its release-local snapshots must be the same bytes, not stale pre-promotion templates.
    if manifest.get("status") in {"candidate", "ready"}:
        for snapshot in sorted((root / "releases" / release / "profiles").glob("*.json")):
            current = root / "profiles" / snapshot.name
            require(current.is_file() and snapshot.read_bytes() == current.read_bytes(),
                    f"{snapshot.relative_to(root)} must byte-equal profiles/{snapshot.name}",
                    errors)
    predecessor = predecessor_manifest(root, release)
    if predecessor is None:
        return
    runtime = manifest.get("components", {}).get("ninfer", {})
    previous_runtime = predecessor.get("components", {}).get("ninfer", {})
    if runtime.get("source_archive_url") != previous_runtime.get("source_archive_url"):
        for field in ("source_archive_bytes", "checksums_sha256"):
            require(runtime.get(field) is not None
                    and runtime.get(field) != previous_runtime.get(field),
                    f"components.ninfer.{field} must differ from the predecessor "
                    "when source_archive_url changes",
                    errors)


def unchanged_native_variant(variant: dict[str, Any], predecessor: dict[str, Any] | None) -> bool:
    return predecessor is not None and all(variant.get(key) == predecessor.get(key) for key in (
        "release_tag", "package_sha256", *NATIVE_IDENTITY_FIELDS, "maximum_context_tokens", "runtime_shape"))


PROVENANCE_CLAIM_RE = re.compile(
    r"\b(?:re-?cut|newly[- ]cut|fresh(?:ly)?[- ]cut|re-?built|rebuild|carried|carry-over"
    r"|(?:same|identical|single|one)[-\s]+(?:\w+[-\s]+){0,2}(?:source|revision|commit)"
    r"|derive[sd]?\s+from)\b", re.IGNORECASE)

# Paths omit the document title. These are the predecessor-reference locations in
# the versioned guide, not keywords that an unrelated instruction can borrow.
MarkdownLocation = tuple[str, tuple[str, ...]]
ROLLBACK_LOCATIONS: frozenset[MarkdownLocation] = frozenset({
    ("docs/QUICKSTART.md", ("Shared native operation and fallback", "Package selection and fallback")),
})
TIER_TWO_LOCATIONS: frozenset[tuple[MarkdownLocation, str]] = frozenset({
    (("docs/QUICKSTART.md", ("Current release at a glance",)), "- **Checkpoint boundary:**"),
    (("docs/QUICKSTART.md", ("3. Prepare the model and key on the inference host",)), "Release "),
    (("docs/QUICKSTART.md", ("4. Start NInfer on the inference host",)), "For an upgrade from "),
})
PREDECESSOR_GUIDE_LOCATIONS: frozenset[tuple[MarkdownLocation, str]] = frozenset({
    (("docs/QUICKSTART.md", ()), "> **Prepared guide:"),
    (("docs/QUICKSTART.md", ()), "> **Versioned guide:"),
    (("docs/QUICKSTART.md", ("Acceptance evidence",)), "Fresh "),
    (("docs/QUICKSTART.md", ("Current release at a glance",)), "- **Legacy owners:**"),
})
EVIDENCE_LINK_LOCATIONS: dict[MarkdownLocation, tuple[str, ...]] = {
    ("docs/QUICKSTART.md", ("OMP client",)): (
        r"\[release notes\]\(\.\./releases/v\d+\.\d+\.\d+/NINFER_RELEASE_NOTES\.md\)",
        r"\[v\d+\.\d+\.\d+ client→\d+\.\d+\.\d+ review\]\(measurements/[^)\s]+\)",
        r"v\d+\.\d+\.\d+ client→\d+\.\d+\.\d+ review",
    ),
    ("docs/QUICKSTART.md", ("3. Prepare the model and key on the inference host",)): (
        r"\[(v\d+\.\d+\.\d+) compatibility matrix\]\(\.\./releases/\1/COMPATIBILITY\.md\)",
    ),
    ("docs/QUICKSTART.md", ("Current release at a glance",)): (
        r"\[manifest\]\(\.\./releases/v\d+\.\d+\.\d+/manifest\.json\)",
    ),
    ("docs/QUICKSTART.md", ("Acceptance evidence",)): (
        r"\[qualification summary\]\(\.\./releases/v\d+\.\d+\.\d+/qualification\.json\)",
    ),
}


def markdown_heading_paths(text: str) -> list[tuple[str, ...]]:
    """Read real Markdown headings only; fenced examples cannot change a location."""
    paths = []
    headings: list[tuple[int, str]] = []
    fence: str | None = None
    for line in text.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            if fence is None:
                fence = marker[1]
            elif marker[1][0] == fence[0] and len(marker[1]) >= len(fence):
                fence = None
        elif fence is None:
            heading = re.match(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*#*\s*$", line)
            if heading:
                level = len(heading[1])
                headings = [item for item in headings if item[0] < level]
                if level > 1:
                    # The client version is an identity, not a different authoring slot.
                    title = re.sub(r"^OMP \d+\.\d+\.\d+ client$", "OMP client", heading[2])
                    headings.append((level, title))
        paths.append(tuple(title for _, title in headings))
    return paths


def guide_reference_location(location: MarkdownLocation, block: str, *, tier_two: bool = False,
                             position: int | None = None) -> bool:
    if tier_two and position is not None and any(
            match.start() <= position < match.end()
            for pattern in EVIDENCE_LINK_LOCATIONS.get(location, ())
            for match in re.finditer(pattern, block)):
        return True
    if tier_two and any(location == section and block.lstrip().startswith(prefix)
                        for section, prefix in PREDECESSOR_GUIDE_LOCATIONS):
        # Only the immutable predecessor-guide link is historical, not another
        # instruction or claim in its surrounding banner or paragraph.
        return position is not None and any(
            match.start() <= position < match.end() for match in re.finditer(
                r"\[(?:immutable )?(v\d+\.\d+\.\d+) guide\]"
                r"\(https://github\.com/alphastorm/omp-ninfer/blob/\1/docs/QUICKSTART\.md\)", block))
    allowed = location in ROLLBACK_LOCATIONS or (
        tier_two and any(location == section and block.lstrip().startswith(prefix)
                         for section, prefix in TIER_TWO_LOCATIONS))
    if not allowed:
        return False
    if position is None:
        return True
    # A predecessor reference does not exempt the current identity in the same
    # paragraph or table row. Roles are considered only inside the closed locations.
    prefix = re.split(r"[,;]|[.!?](?=\s)", block[:position])[-1]
    roles = re.findall(
        r"\b(?:current|rollback|predecessor|retained|incumbent|upgrade\s+from"
        r"|matching\s+published|keeping\s+a)\b", prefix, re.IGNORECASE)
    return bool(roles and roles[-1].lower() != "current")


def mask_generated_sentences(text: str, generated: tuple[str, ...]) -> str:
    """Mask only complete generated sentences, preserving source offsets and lines."""
    for statement in generated:
        for match in reversed(list(re.finditer(re.escape(statement), text))):
            prefix, suffix = text[:match.start()], text[match.end():]
            if ((not prefix.strip() or re.search(r"(?:[.!?]\s+|\n[ \t]*\n[ \t]*)\Z", prefix))
                    and (not suffix or suffix[0].isspace())):
                text = text[:match.start()] + re.sub(r"[^\n]", " ", match[0]) + suffix
    return text


def markdown_prose(text: str) -> str:
    text = re.sub(r"(`+)(?!`).*?(?<!`)\1(?!`)",
                  lambda match: re.sub(r"[^\n]", " ", match[0]), text, flags=re.DOTALL)
    return re.sub(r"(?<=\]\()[^)]+(?=\))", lambda match: " " * len(match[0]), text)


def markdown_units(text: str, file: str, *,
                   generated: tuple[str, ...] = ()) -> Iterator[tuple[MarkdownLocation, int, str]]:
    """Yield located source sentences, excluding fenced code and exact generated sentences."""
    paths = markdown_heading_paths(text)
    first, paragraph = 0, []
    fence: str | None = None

    def units() -> Iterator[tuple[MarkdownLocation, int, str]]:
        if not paragraph:
            return
        body = "\n".join(paragraph)
        location = (file, paths[first - 1])
        if guide_reference_location(location, body, tier_two=True):
            return
        visible = markdown_prose(mask_generated_sentences(body, generated))
        for match in re.finditer(r"\S[\s\S]*?(?:[.!?](?=\s|$)|\Z)", visible):
            yield location, first + body.count("\n", 0, match.start()), body[match.start():match.end()]

    for number, line in enumerate([*text.splitlines(), ""], 1):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        heading = re.match(r"^ {0,3}#{1,6}[ \t]+", line)
        item = re.match(r"^\s*(?:[-+*]|\d+[.)])\s+|^\s*\|", line)
        if marker or not line.strip() or (fence is None and (heading or item)):
            yield from units()
            paragraph = []
        if marker:
            if fence is None:
                fence = marker[1]
            elif marker[1][0] == fence[0] and len(marker[1]) >= len(fence):
                fence = None
        elif fence is None and line.strip():
            first = first if paragraph else number
            paragraph.append(line)
            if heading:
                yield from units()
                paragraph = []


def validate_markdown_component_provenance(root: Path, release: str, statement: str,
                                           errors: list[str]) -> None:
    notes = root / "releases" / release / "NINFER_RELEASE_NOTES.md"
    guide = root / "docs/QUICKSTART.md"
    documents = [notes] if notes.is_file() else []
    if guide.is_file():
        text = guide.read_text(encoding="utf-8")
        units = list(markdown_units(text, "docs/QUICKSTART.md"))
        declaration = next((match[1] for _, _, sentence in units
                            if (match := re.search(
                                r"\*\*(?:Prepared|Versioned) guide:[ \t]+(v\d+\.\d+\.\d+)(?![\w.-])",
                                sentence))), None)
        newest = max((path.parent.name for path in (root / "releases").glob("*/manifest.json")
                      if ga_release(path.parent.name)), key=product_version, default=release)
        if declaration == release or (declaration is None and newest == release):
            documents.append(guide)
    for document in documents:
        label = document.relative_to(root).as_posix()
        for _, line, sentence in markdown_units(document.read_text(encoding="utf-8"), label,
                                                generated=(statement,)):
            errors.extend(provenance_claim_errors(markdown_prose(sentence), f"{label}:{line}"))


def validate_component_tag_bindings(root: Path, release: str, manifest: dict[str, Any],
                                    errors: list[str]) -> None:
    """New tags may advance without code edits, but published artifact bindings never change."""
    current = product_version(release) or (0, 0, 0)
    if current < (0, 20, 0):
        return
    components = manifest.get("components", {})
    runtime = components.get("ninfer", {})
    tag = runtime.get("release_tag")
    require(isinstance(tag, str) and RUNTIME_COMPONENT_TAG_RES["rtx5090-container"].fullmatch(tag) is not None,
            "components.ninfer.release_tag is invalid", errors)
    if isinstance(tag, str):
        source_tag = tag.replace("-beta.", "-source.")
        for field, tags in (("sbom_url", (tag,)), ("source_archive_url", (tag, source_tag))):
            url = runtime.get(field)
            parsed = urlparse(url) if isinstance(url, str) else None
            path = unquote(parsed.path) if parsed is not None else ""
            bound = (parsed is not None and parsed.scheme == "https" and parsed.netloc == "github.com"
                     and not parsed.params and not parsed.query and not parsed.fragment
                     and not any(part in (".", "..") for part in path.split("/"))
                     and any(path.startswith(f"/alphastorm/ninfer/releases/download/{bound_tag}/")
                             and len(path) > len(f"/alphastorm/ninfer/releases/download/{bound_tag}/")
                             for bound_tag in tags))
            require(bound, f"components.ninfer.{field} must bind its component release", errors)
    bindings = [(runtime.get("release_tag"), "oci_manifest_digest", runtime.get("oci_manifest_digest"))]
    bindings.extend((item.get("release_tag"), "package_sha256", item.get("package_sha256"))
                    for item in components.get("ninfer_variants", []) if isinstance(item, dict))
    for path in sorted((root / "releases").glob("*/manifest.json")):
        version = product_version(path.parent.name)
        if version is None or version >= current:
            continue
        previous = load_json(path).get("components", {})
        earlier = [previous.get("ninfer", {}), *previous.get("ninfer_variants", [])]
        for old in earlier:
            for bound_tag, field, digest in bindings:
                if isinstance(bound_tag, str) and old.get("release_tag") == bound_tag:
                    require(old.get(field) == digest,
                            f"component tag {bound_tag} is rebound to a different {field} "
                            f"than {path.parent.name}", errors)


def provenance_clause(label: str, tag: str, carried_from: str | None) -> str:
    action = f"carried unchanged from {carried_from}" if carried_from else "re-cut for this release"
    return f"{label} `{tag}` {action}"


def component_provenance_parts(
    root: Path, release: str, manifest: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, str]]:
    """Derive runtime cut/carry facts solely from this manifest and its ready predecessor.

    Returns the provenance record and, per component id, the one generated clause that
    describes it. Tools that describe a single component use its clause verbatim.
    """
    predecessor = predecessor_manifest(root, release)
    components = manifest.get("components", {})
    previous = (predecessor or {}).get("components", {})
    previous_variants = {row["id"]: row for row in previous.get("ninfer_variants", [])}
    variants = {row["id"]: row for row in components.get("ninfer_variants", [])}
    runtime = components.get("ninfer", {})
    previous_runtime = previous.get("ninfer", {})
    carried_runtime = predecessor is not None and all(
        runtime.get(key) == previous_runtime.get(key) for key in (
            "release_tag", "oci_manifest_digest", "server_binary_sha256", "source_commit"))
    identities = [("rtx5090-container", "RTX 5090 container", runtime, carried_runtime)]
    for component_id in NINFER_VARIANT_IDS:
        if component_id in variants:
            variant = variants[component_id]
            label = f"RTX {component_id.split('-')[0].removeprefix('rtx')} native Windows"
            identities.append((component_id, label, variant,
                               unchanged_native_variant(variant, previous_variants.get(component_id))))
    rows, clauses = [], {}
    for component_id, label, identity, carried in identities:
        tag, source = identity.get("release_tag"), identity.get("source_commit")
        if not isinstance(tag, str) or not tag or not isinstance(source, str) or not GIT_SHA_RE.fullmatch(source):
            raise ContractError(f"component provenance {component_id} requires a release tag and source commit")
        carried_from = predecessor["release"] if carried else None
        rows.append({"id": component_id, "release_tag": tag, "source_commit": source,
                     "disposition": "carried" if carried else "recut", "carried_from": carried_from})
        clauses[component_id] = provenance_clause(label, tag, carried_from)
    distinct = len({row["source_commit"] for row in rows})
    record = {
        "components": rows,
        "distinct_source_commits": distinct,
        "statement": "Runtime components: " + "; ".join(clauses.values())
                     + f". They were built from {distinct} distinct NInfer source commits.",
    }
    return record, clauses


def component_provenance(root: Path, release: str, manifest: dict[str, Any]) -> dict[str, Any]:
    return component_provenance_parts(root, release, manifest)[0]


def provenance_claim_errors(value: Any, label: str, *, statement: str = "",
                            clauses: tuple[str, ...] = ()) -> list[str]:
    """Generated statements and clauses are the only admitted provenance vocabulary in public prose."""
    errors = []
    for path, text in walk_string_fields(value, label):
        if not any(character.isspace() for character in text):
            continue
        prose = text
        for generated in (statement, *clauses):
            if generated:
                prose = prose.replace(generated, "")
        match = PROVENANCE_CLAIM_RE.search(prose)
        if match is not None:
            errors.append(f"{path} makes an ungenerated component provenance claim: {match[0]!r}")
    return errors


def validate_component_provenance(
    root: Path, release: str, manifest: dict[str, Any], compatibility: dict[str, Any],
    qualification: dict[str, Any], errors: list[str], *, acceptance: bool = False,
) -> None:
    if (product_version(release) or (0, 0, 0)) < (0, 20, 0):
        return
    provenance, component_clauses = component_provenance_parts(root, release, manifest)
    statement = provenance["statement"]
    clauses = tuple(component_clauses.values())
    release_root = root / "releases" / release
    external_path = release_root / "acceptance/composed-external-installation.json"
    external = load_json(external_path) if external_path.is_file() else {}
    if not acceptance:
        documents = [("manifest", manifest), ("compatibility", compatibility),
                     ("qualification", qualification)]
        for name in ("composed-external-installation", "documented-routes"):
            path = release_root / "acceptance" / f"{name}.json"
            if path.is_file():
                documents.append((f"acceptance/{name}.json",
                                  external if path == external_path else load_json(path)))
        for label, document in documents:
            errors.extend(provenance_claim_errors(document, label, statement=statement, clauses=clauses))
        validate_markdown_component_provenance(root, release, statement, errors)
        return
    require(external.get("component_provenance") == provenance,
            "composed acceptance component_provenance must equal the manifest-derived record", errors)
    note = qualification.get("composition", {}).get("external_installation_acceptance", {}).get("note")
    scope = qualification.get("documented_route_acceptance", {}).get("scope")
    for label, value in (("qualification composition acceptance note", note),
                         ("qualification documented route scope", scope)):
        require(isinstance(value, str) and value.startswith(statement),
                f"{label} must start with the generated component provenance statement", errors)
    plan_path = release_root / "plan.json"
    if plan_path.is_file():
        plan = load_json(plan_path)
        planned = {row.get("id"): row.get("disposition") for row in plan.get("components", [])
                   if isinstance(row, dict)}
        require(planned == {row["id"]: row["disposition"] for row in provenance["components"]},
                "plan component dispositions must equal the manifest-derived component provenance", errors)


def native_shape(root: Path, variant: dict[str, Any]) -> dict[str, Any] | None:
    shape = variant.get("runtime_shape")
    if isinstance(shape, dict):
        return {"speculative_backend": shape.get("speculative_backend"), "fit": shape.get("fit")}
    # Historical MTP rows predate runtime_shape. Read their hash-bound qualification,
    # whose config records the actual slots/headroom; MTP never uses the DFlash2 load seam.
    qualification = variant.get("qualification", {})
    summary = qualification.get("summary")
    if not isinstance(summary, str):
        return None
    path = (root / summary).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file() or (
            sha256_file(path) != qualification.get("sha256")):
        return None
    config = load_json(path).get("configuration", {})
    if config.get("speculative_backend") != "mtp":
        return None
    return {"speculative_backend": "mtp", "fit": {
        "device_state_slots": config.get("device_state_slots"),
        "admission_headroom_mib": config.get("admission_headroom_mib"),
        "draft_mlp_device_format": "artifact", "token_embedding_residency": "device",
    }}


def native_evidence_path(root: Path, release: str, reference: Any, label: str,
                         errors: list[str], incoming: Path | None = None, *,
                         carried: bool = False) -> Path | None:
    """Check a native evidence edge even when no observed gate names the file."""
    if not isinstance(reference, dict) or set(reference) != {"path", "sha256"}:
        errors.append(f"{label} must bind path and sha256")
        return None
    relative = reference.get("path")
    destination = (root / relative).resolve() if isinstance(relative, str) else root.resolve()
    directory = root / "releases" if carried else root / "releases" / release / "qualification"
    valid_path = (isinstance(relative, str) and not Path(relative).is_absolute()
                  and destination.is_relative_to(directory.resolve()))
    require(valid_path, f"{label}.path must stay inside release qualification", errors)
    require_sha(reference.get("sha256"), f"{label}.sha256", errors)
    if not valid_path:
        return None
    path = incoming if incoming is not None else destination
    if not path.is_file():
        errors.append(f"{label} file must exist")
        return None
    require(sha256_file(path) == reference.get("sha256"), f"{label} SHA-256 must match bytes", errors)
    return path


def native_evidence(root: Path, release: str, variant: dict[str, Any], field: str,
                    errors: list[str], incoming: Path | None = None) -> dict[str, Any] | None:
    label = f"{variant.get('id')}.qualification.{field}"
    path = native_evidence_path(root, release, variant.get("qualification", {}).get(field),
                                label, errors, incoming)
    if path is None:
        return None
    value = load_json(path)
    for text in walk_strings(value):
        for marker in PRIVATE_MARKERS:
            require(marker not in text, f"{label} contains private marker {marker!r}", errors)
    require(value.get("raw_prompts_outputs_or_secrets_included") is False,
            f"{label} must exclude raw prompts, outputs and secrets", errors)
    return value


def validate_quality_screen(root: Path, release: str, variant: dict[str, Any],
                            errors: list[str], incoming: Path | None = None) -> None:
    value = native_evidence(root, release, variant, "quality_screen", errors, incoming)
    if value is None:
        return
    label = f"{variant.get('id')}.qualification.quality_screen"
    require(value.get("artifact_type") == "omp-ninfer.quality-screen-verdict"
            and value.get("schema_version") == 1, f"{label} must be a schema-1 quality verdict", errors)
    require(value.get("verdict") == "pass" and value.get("validity", {}).get("valid") is True,
            f"{label} must pass and be valid", errors)
    from quality_screen import validate_native_arms
    from redaction_screen import ScreenError, native_arm
    runs = value.get("runs", {})
    try:
        selected = {role: {**runs[role], "arm": native_arm(runs[role]["arm"])} for role in (
            "production", "candidate", "production_determinism", "candidate_determinism")}
        validate_native_arms(selected)
    except (ScreenError, KeyError, TypeError, ValueError):
        errors.append(f"{label} must bind four valid native arms with fresh determinism identity "
                      "and frozen corpus membership")
        return
    candidate, production = selected["candidate"]["arm"], selected["production"]["arm"]
    predecessor = predecessor_native_variant(root, release, variant["id"])
    require(predecessor is not None, f"{label} must bind a predecessor variant", errors)
    for key in ("package_sha256", *NATIVE_IDENTITY_FIELDS):
        require(candidate.get(key) == variant.get(key),
                f"{label} candidate {key} must match the variant", errors)
        require(predecessor is not None and production.get(key) == predecessor.get(key),
                f"{label} production {key} must match the predecessor", errors)
    require(production["lane"] == variant["id"].split("-")[0],
            f"{label} production lane must match the variant", errors)


def validate_native_identity_proof(root: Path, release: str, variant: dict[str, Any],
                                  predecessor: dict[str, Any] | None, errors: list[str],
                                  incoming: Path | None = None,
                                  incoming_profile: dict[str, bytes] | None = None) -> None:
    """Bind identity admission to packaged policy and the latest ready product's incumbent."""
    value = native_evidence(root, release, variant, "identity_proof", errors, incoming)
    if value is None or native_profile(root, release, variant, errors, incoming_profile) is None:
        return
    if predecessor is None:
        errors.append(f"{variant['id']}.qualification.identity_proof requires a published predecessor")
        return
    reference = variant["qualification"]["release_spec"]
    data = (incoming_profile["release-spec.json"] if incoming_profile is not None
            else (root / reference["path"]).read_bytes())
    from speed_gate import validate_identity_proof
    try:
        validate_identity_proof(value, root, release, variant, predecessor, json.loads(data))
    except (OSError, ValueError) as error:
        errors.append(f"{variant['id']}.qualification.identity_proof: {error}")


def validate_t1_parity(root: Path, release: str, variant: dict[str, Any],
                       predecessor: dict[str, Any] | None, errors: list[str],
                       incoming: Path | None = None) -> None:
    value = native_evidence(root, release, variant, "t1_parity", errors, incoming)
    if value is None:
        return
    label = f"{variant['id']}.qualification.t1_parity"
    allowed = {"artifact_type", "schema_version", "status", "lane", "predecessor", "candidate",
               "case_ids_sha256", "compared", "identical", "comparison_method",
               "raw_prompts_outputs_or_secrets_included"}
    require(set(value) == allowed and value.get("artifact_type") == "omp-ninfer.native-t1-parity"
            and value.get("schema_version") == 1 and value.get("status") == "passed",
            f"{label} must be a content-safe schema-1 native T1 receipt", errors)
    require(value.get("lane") == variant["id"].split("-")[0], f"{label} lane must match", errors)
    require(value.get("case_ids_sha256") == T1_CASE_IDS_SHA256
            and value.get("compared") == 84 and value.get("identical") == 84
            and value.get("comparison_method") == T1_COMPARISON_METHOD,
            f"{label} requires 84/84 actual retained output-byte comparisons on the frozen corpus", errors)
    for role, row in (("candidate", variant), ("predecessor", predecessor or {})):
        identity = value.get(role, {})
        require(isinstance(identity, dict) and set(identity) == set(NATIVE_IDENTITY_FIELDS),
                f"{label}.{role} must carry only server/config/model hashes", errors)
        for key in NATIVE_IDENTITY_FIELDS:
            require(isinstance(identity, dict) and identity.get(key) == row.get(key)
                    and isinstance(row.get(key), str) and SHA256_RE.fullmatch(row[key]) is not None,
                    f"{label}.{role}.{key} must match the bound {role}", errors)
    shape = native_shape(root, variant)
    current_shape, previous_shape = variant.get("runtime_shape"), (predecessor or {}).get("runtime_shape")
    require(predecessor is not None and shape is not None and shape["speculative_backend"] == "mtp"
            and shape == native_shape(root, predecessor)
            and (not isinstance(previous_shape, dict) or current_shape == previous_shape),
            f"{label} exemption requires unchanged predecessor MTP backend and fit", errors)


def validate_native_fit(root: Path, release: str, variant: dict[str, Any],
                        errors: list[str], incoming: Path | None = None,
                        incoming_profile: dict[str, bytes] | None = None) -> None:
    value = native_evidence(root, release, variant, "fit", errors, incoming)
    if value is None:
        return
    label = f"{variant['id']}.qualification.fit"
    require(value.get("artifact_type") == "omp-ninfer.native-fit" and value.get("schema_version") == 1
            and value.get("status") == "passed", f"{label} must be a passed schema-1 fit receipt", errors)
    identity = value.get("identity", {})
    for key in ("package_sha256", *NATIVE_IDENTITY_FIELDS):
        require(identity.get(key) == variant.get(key), f"{label} {key} must match the variant", errors)
    shape = native_shape(root, variant)
    require(value.get("runtime_shape") == variant.get("runtime_shape"),
            f"{label} runtime_shape must match the variant", errors)
    require(value.get("maximum_context_tokens") == variant.get("maximum_context_tokens")
            and type(variant.get("maximum_context_tokens")) is int and variant["maximum_context_tokens"] > 0,
            f"{label} must qualify the exact advertised context ceiling", errors)
    required = {"rtx3090-windows-native": 768, "rtx4090-windows-native": 640}[variant["id"]]
    fit = shape.get("fit", {}) if shape else {}
    require(type(fit.get("device_state_slots")) is int and fit["device_state_slots"] >= 0
            and type(fit.get("admission_headroom_mib")) is int and fit["admission_headroom_mib"] >= required
            and fit.get("draft_mlp_device_format") == "Q4_G64_FP16"
            and fit.get("token_embedding_residency") == "host-mapped",
            f"{label} DFlash2 fit must bind candidate slots, lane headroom and the native load seam", errors)
    if (product_version(release) or (0, 0, 0)) >= (0, 16, 0):
        configuration = native_profile(root, release, variant, errors, incoming_profile)
        require(configuration is not None and matches_native_configuration(value.get("configuration"), configuration),
                f"{label} configuration must match the exact authenticated candidate policy", errors)
    observed = value.get("measured_admission_headroom_mib")
    declared = fit.get("admission_headroom_mib")
    require(type(observed) in (int, float) and observed >= required
            and type(declared) is int and observed >= declared,
            f"{label} measured headroom must meet the lane requirement", errors)
    weights = value.get("effective_weights", {})
    for key in ("converted_device_bytes", "host_mapped_bytes"):
        require(type(weights.get(key)) is int and weights[key] > 0,
                f"{label} effective_weights.{key} must be positive", errors)


def validate_native_quality(root: Path, release: str, variant: dict[str, Any], errors: list[str],
                            *, incoming_screen: Path | None = None, incoming_parity: Path | None = None,
                            incoming_identity_proof: Path | None = None,
                            incoming_fit: Path | None = None,
                            incoming_profile: dict[str, bytes] | None = None) -> None:
    qualification = variant.get("qualification", {})
    if not isinstance(qualification, dict):
        return
    version = product_version(release)
    if version is None or version < QUALITY_SCREEN_FROM:
        if "quality_screen" in qualification:
            validate_quality_screen(root, release, variant, errors, incoming_screen)
        return
    predecessor = predecessor_native_variant(root, release, variant["id"])
    shape = native_shape(root, variant)
    previous_shape = native_shape(root, predecessor) if predecessor is not None else None
    carried = unchanged_native_variant(variant, predecessor) and shape == previous_shape
    if carried:
        previous_bindings = (predecessor or {}).get("qualification", {})
        for field in ("quality_screen", "identity_proof", "fit"):
            if field in previous_bindings:
                require(qualification.get(field) == previous_bindings[field],
                        f"{variant['id']}.qualification.{field} must match the carried predecessor binding",
                        errors)
            if field in qualification:
                native_evidence_path(root, release, qualification[field],
                                     f"{variant['id']}.qualification.{field}", errors,
                                     {"quality_screen": incoming_screen, "identity_proof": incoming_identity_proof,
                                      "fit": incoming_fit}[field],
                                     carried=True)
        # Inherited screens describe their original production/candidate pair,
        # not a fresh comparison with this release's immediate predecessor.
        if "quality_screen" in qualification and "quality_screen" not in previous_bindings:
            validate_quality_screen(root, release, variant, errors, incoming_screen)
        if "identity_proof" in qualification and "identity_proof" not in previous_bindings:
            validate_native_identity_proof(root, release, variant, predecessor, errors,
                                           incoming_identity_proof, incoming_profile)
        return
    if "quality_screen" in qualification:
        validate_quality_screen(root, release, variant, errors, incoming_screen)
    if "identity_proof" in qualification:
        require("quality_screen" not in qualification and "t1_parity" not in qualification,
                f"{variant['id']} must select only one native quality admission receipt", errors)
        validate_native_identity_proof(root, release, variant, predecessor, errors,
                                       incoming_identity_proof, incoming_profile)
    require(isinstance(shape, dict) and shape.get("speculative_backend") in ("mtp", "dflash2")
            and isinstance(shape.get("fit"), dict) and set(shape["fit"]) == set(FIT_FIELDS),
            f"{variant['id']}.runtime_shape must bind backend and fit", errors)
    if "t1_parity" in qualification:
        validate_t1_parity(root, release, variant, predecessor, errors, incoming_parity)
    elif "quality_screen" not in qualification and "identity_proof" not in qualification:
        errors.append(f"{variant['id']}.qualification.quality_screen is required for a new native runtime; "
                      "unchanged MTP rebuilds may bind 84/84 t1_parity instead")
    if shape and shape.get("speculative_backend") == "dflash2":
        require("quality_screen" in qualification or "identity_proof" in qualification,
                f"{variant['id']} DFlash2 requires qualification.quality_screen or decision-authorized identity_proof", errors)
        validate_native_fit(root, release, variant, errors, incoming_fit, incoming_profile)


def validate_server_arguments(
    profile: dict[str, Any], label: str, errors: list[str], lane: dict | None = None
) -> None:
    transport = profile.get("transport", {})
    model = profile.get("model", {})
    server = profile.get("server", {})
    provider = profile.get("omp_provider", {})
    arguments = server.get("arguments", [])
    if not isinstance(arguments, list) or not all(isinstance(item, str) for item in arguments):
        require(False, f"{label}: server.arguments must be a string array", errors)
        return

    expected_values = {
        # The server binds every interface inside its own network namespace; Docker publishes
        # that port on the runtime host's loopback. A host-network bind is unreachable from the
        # operator on Docker Desktop, where "host" means the engine VM (omp-ninfer#15).
        "--host": "0.0.0.0",
        "--port": str(server.get("container_port")),
        "--model-id": model.get("public_id"),
        "--deployment-profile": server.get("deployment_profile"),
        "--max-context": str(provider.get("context_window")),
        "--session-checkpoint-dir": server.get("checkpoint_mount_target"),
    }
    for flag, expected in expected_values.items():
        require(isinstance(expected, str) and expected not in {"", "None"},
                f"{label}: cannot derive {flag} from structured profile fields", errors)
        require(arguments.count(flag) == 1 and argument_value(arguments, flag) == expected,
                f"{label}: {flag} must occur once and equal {expected}", errors)
    if lane is not None:
        require(tuning_arguments(arguments) == lane.get("arguments"),
                f"{label}: tuning arguments must equal the release-local RTX 5090 template", errors)
        require(all(profile.get("runtime_host", {}).get(key) == lane.get(key) for key in
                    ("minimum_runtime_memory_mib", "container_memory_mib", "minimum_disk_gib"))
                and profile.get("runtime_host", {}).get("minimum_free_memory_mib") == lane.get("container_memory_mib")
                and server.get("status_schema_version") == lane.get("status_schema_version"),
                f"{label}: runtime floors and status schema must match the release-local template", errors)
        require(all(provider.get(key) == lane.get(key) for key in
                    ("thinking_efforts", "effort_map", "maximum_output_tokens")),
                f"{label}: provider reasoning and output bounds must match the release-local template", errors)
    else:
        for flag in REQUIRED_TUNING_VALUES:
            value = argument_value(arguments, flag)
            require(arguments.count(flag) == 1 and isinstance(value, str) and bool(value),
                    f"{label}: {flag} must occur once with a non-empty value", errors)
        for flag in REQUIRED_SERVER_FLAGS:
            require(arguments.count(flag) == 1, f"{label}: must include {flag} exactly once", errors)
    if lane is None and server.get("status_schema_version") == 2:
        require(argument_value(arguments, "--host-context-mib") == "20867.734375",
                f"{label}: unified Host budget must preserve 21881405440 bytes", errors)
        for flag in ("--host-state-slots", "--host-kv-mib", "--max-private-continuations"):
            require(flag not in arguments, f"{label}: obsolete K5 flag {flag}", errors)
    require("--api-key" not in arguments, f"{label}: must not embed an API key", errors)


# Flags the launcher derives from the release and profile identities rather than from the
# profile's tuning; the lifecycle tool passes their equivalents itself and excludes them from
# the configuration it hashes.
IDENTITY_FLAGS = frozenset({
    "--host", "--port", "--model-id", "--binary-sha256", "--artifact-sha256",
    "--config-sha256", "--deployment-profile", "--session-checkpoint-dir",
})


def tuning_arguments(arguments: list[str]) -> list[str]:
    """The profile's arguments minus the identity flags: the configuration that is hashed."""
    tuning: list[str] = []
    skip = 0
    for item in arguments:
        if skip:
            skip -= 1
            continue
        if item in IDENTITY_FLAGS:
            skip = 1
            continue
        tuning.append(item)
    return tuning


def configuration_identity(profile: dict[str, Any]) -> str:
    """SHA-256 of the configuration the public launcher runs, as the runtime fork's lifecycle
    tool (tools/lifecycle/ninfer_container.py, canonical_identity) computes it for the same
    configuration. The launcher refuses to start a container whose declared identity is not
    this value, and a ready release must record it - so the identity a stranger's server echoes
    names the configuration it is running, never one qualified elsewhere."""
    server = profile.get("server", {})
    canonical = {
        "bind_host": server.get("published_bind_host"),
        "api_key_configured": True,
        "args": tuning_arguments(server.get("arguments", [])),
        "deployment_profile": server.get("deployment_profile"),
        "model_id": profile.get("model", {}).get("public_id"),
        "port": server.get("published_port"),
        "request_log_configured": True,
        "checkpoint_configured": True,
        "checkpoint_mount_target": server.get("checkpoint_mount_target"),
        "checkpoint_seccomp_sha256": server.get("checkpoint_seccomp_sha256"),
        "restart_policy": server.get("restart_policy"),
    }
    if isinstance(table := server.get("spec_cost_table"), dict):
        canonical["spec_cost_table"] = {"sha256": table.get("sha256"), "mount_target": pins.MOUNT_TARGET}
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def checkpoint_host_directory(release: str) -> str:
    """The release-specific host store; the container mount remains stable."""
    version = product_version(release) or (0, 0, 0)
    if version[:2] < (0, 17):
        return "checkpoints-v013"
    major, minor, patch = version
    return f"checkpoints-v{major}{minor:02d}" + (f"-{patch}" if patch else "")


def validate_profile_contract(
    profile: dict[str, Any],
    label: str,
    release: Any,
    model: dict[str, Any],
    public_model_id: Any,
    deployment_profile: Any,
    errors: list[str],
    upstream_client: bool = False,
    per_model_stateful: bool = False,
    lane: dict | None = None,
) -> None:
    require(profile.get("schema_version") == 1, f"{label}: schema_version must be 1", errors)
    require(profile.get("release") == release, f"{label}: release must match the manifest", errors)

    transport = profile.get("transport", {})
    require(transport.get("client_bind_host") == "127.0.0.1",
            f"{label}: client endpoint must bind loopback", errors)
    require(transport.get("runtime_bind_host") == "127.0.0.1",
            f"{label}: runtime endpoint must bind loopback", errors)
    require(transport.get("client_port") == transport.get("runtime_port") == 18089,
            f"{label}: loopback ports must both be 18089", errors)
    require(transport.get("silent_cloud_fallback") is False,
            f"{label}: silent cloud fallback must be disabled", errors)

    server = profile.get("server", {})
    require(server.get("deployment_profile") == deployment_profile,
            f"{label}: deployment_profile must match the manifest", errors)
    require(server.get("restart_policy") == "no", f"{label}: restart_policy must be no", errors)
    require(server.get("container_network_mode") == "bridge",
            f"{label}: container network mode must be bridge", errors)
    require(server.get("container_port") == 8080,
            f"{label}: container port must be 8080", errors)
    require(server.get("published_bind_host") == transport.get("runtime_bind_host") == "127.0.0.1",
            f"{label}: published port must bind the runtime host loopback", errors)
    require(server.get("published_port") == transport.get("runtime_port"),
            f"{label}: published port must be the transport's runtime port", errors)
    checkpoint_target = "/checkpoints-v013" if server.get("status_schema_version") == 2 else "/checkpoints"
    require(server.get("checkpoint_mount_target") == checkpoint_target,
            f"{label}: checkpoint mount target must be {checkpoint_target}", errors)
    if server.get("status_schema_version") == 2:
        checkpoint_host = checkpoint_host_directory(release)
        require(server.get("checkpoint_host_directory") == checkpoint_host,
                f"{label}: checkpoint host directory must be {checkpoint_host}", errors)
    seccomp_path = server.get("checkpoint_seccomp_profile")
    require(seccomp_path == "examples/manual-tunnel/ninfer_io_uring_seccomp.json",
            f"{label}: checkpoint seccomp profile must be the repository-owned io_uring profile",
            errors)
    require(isinstance(server.get("checkpoint_seccomp_sha256"), str)
            and SHA256_RE.fullmatch(server.get("checkpoint_seccomp_sha256") or "") is not None,
            f"{label}: checkpoint_seccomp_sha256 must be a SHA-256", errors)
    validate_server_arguments(profile, label, errors, lane)

    omp_provider = profile.get("omp_provider", {})
    require(omp_provider.get("api") == "openai-responses",
            f"{label}: OMP provider API must be openai-responses", errors)
    require(omp_provider.get("base_url") == "http://127.0.0.1:18089/v1",
            f"{label}: OMP provider must use the local loopback endpoint", errors)
    require(omp_provider.get("request_model_id") == public_model_id,
            f"{label}: OMP provider request model must match the manifest", errors)
    if profile.get("status") == "candidate" or per_model_stateful:
        compat = omp_provider.get("compat", {})
        require(upstream_client and isinstance(compat, dict)
                and compat.get("statefulResponses") is True
                and "stateful_responses_environment" not in omp_provider
                and "ninfer_stateful_responses" not in omp_provider,
                f"{label}: per-model client must enable per-model compat.statefulResponses, "
                "not a global environment or fork flag", errors)
    elif upstream_client:
        # Historical stock clients chain Responses turns via PI_OPENAI_STATEFUL=1; the
        # fork's ninferStatefulResponses compat flag does not exist upstream and does nothing there.
        require(omp_provider.get("stateful_responses_environment") == {"PI_OPENAI_STATEFUL": "1"}
                and "ninfer_stateful_responses" not in omp_provider,
                f"{label}: OMP provider must name PI_OPENAI_STATEFUL=1, not the fork's stateful "
                "compat flag", errors)
    else:
        require(omp_provider.get("ninfer_stateful_responses") is True,
                f"{label}: OMP provider must enable NInfer stateful Responses", errors)

    profile_model = profile.get("model", {})
    require(profile_model.get("public_id") == public_model_id,
            f"{label}: model public_id must match the manifest", errors)
    require(profile_model.get("artifact_sha256") == model.get("artifact_sha256"),
            f"{label}: model hash must match the manifest", errors)
    require(profile_model.get("artifact_bytes") == model.get("artifact_bytes"),
            f"{label}: model bytes must match the manifest", errors)


def repository_files(
    root: Path, suffixes: tuple[str, ...], under: str = "", *, tracked_only: bool = False
) -> list[Path]:
    """Files the repository can publish: tracked or untracked but not git-ignored.

    Ignored local artifacts - a RepoPrompt plan export under prompt-exports/, a scratch note - are
    never published, so they must not fail a release. Outside a git work tree every file counts.
    """
    base = root / under if under else root
    if not base.is_dir():
        return []
    command = ["git", "-C", str(root), "ls-files", "-z", "--cached"]
    if not tracked_only:
        command.extend(["--others", "--exclude-standard"])
    command.extend(["--", under or "."])
    listed = subprocess.run(
        command,
        capture_output=True,
    )
    if listed.returncode != 0:
        return sorted(path for path in base.rglob("*") if path.suffix in suffixes and path.is_file())
    paths = {root / name for name in listed.stdout.decode("utf-8").split("\0") if name}
    return sorted(path for path in paths if path.suffix in suffixes and path.is_file())


def deferred_acceptance_link(root: Path, release: str, document: Path, target: str) -> bool:
    """Only this release's own future acceptance outputs may be absent before ready."""
    release_root = (root / "releases" / release).resolve()
    parsed = urlparse(target)
    if parsed.scheme or target.startswith(("#", "//")):
        return False
    relative = unquote(target.split("#", 1)[0].split("?", 1)[0])
    linked = (document.parent / relative).resolve()
    return (bool(relative) and document.resolve().is_relative_to(release_root)
            and linked.is_relative_to(release_root / "acceptance"))


def validate_markdown_links(root: Path, errors: list[str], *,
                            pending_release: str | None = None) -> None:
    resolved_root = root.resolve()
    for document in repository_files(root, (".md",)):
        source = document.read_text(encoding="utf-8")
        targets = MARKDOWN_LINK_RE.findall(source) + MARKDOWN_REFERENCE_RE.findall(source)
        for raw_target in targets:
            target = raw_target.removeprefix("<").removesuffix(">")
            parsed = urlparse(target)
            if parsed.scheme or target.startswith(("#", "//")):
                continue
            relative = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if not relative:
                continue
            linked = (document.parent / relative).resolve()
            require(linked.is_relative_to(resolved_root),
                    f"{document.relative_to(root).as_posix()} link escapes repository: {target}", errors)
            if linked.is_relative_to(resolved_root):
                if pending_release is not None and deferred_acceptance_link(
                        root, pending_release, document, target):
                    continue
                require(linked.exists(),
                        f"{document.relative_to(root).as_posix()} has missing local link: {target}", errors)


def prose_paragraphs(lines: list[str]) -> Iterator[tuple[int, str]]:
    """Each Markdown paragraph outside fenced code, with the number of its first line."""
    fenced = False
    first, paragraph = 0, []
    for number, line in enumerate([*lines, ""], 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and line.strip():
            first = first if paragraph else number
            paragraph.append(line)
            continue
        if paragraph:
            yield first, "\n".join(paragraph)
            paragraph = []


def validate_release_documentation(root: Path, release: str, errors: list[str]) -> None:
    release_re = re.compile(r"(?<![\w.-])" + re.escape(release) + r"(?![\w.-])", re.IGNORECASE)
    for document in repository_files(root, (".md",), tracked_only=True):
        relative = document.relative_to(root).as_posix()
        if relative.startswith("releases/"):
            continue
        lines = document.read_text(encoding="utf-8").splitlines()
        guide = relative == "docs/QUICKSTART.md"
        banner_line = next((number for number, line in enumerate(lines, 1)
                            if line.lstrip().startswith(">")), None) if guide else None
        stale: dict[int, str] = {}
        for number, line in enumerate(lines, 1):
            if PENDING_RELEASE_PROSE_RE.search(line) and (release_re.search(line) or number == banner_line):
                stale[number] = (
                    f"{relative}:{number}: describes {release} as unreleased or pending publication; "
                    "use release-neutral wording before publishing"
                )
        # Sentences wrap, so pending work is read per paragraph. The versioned guide describes
        # only the release it prepares and rarely repeats the version: all of its prose is in
        # scope. Elsewhere a line must name the release.
        for first, paragraph in prose_paragraphs(lines):
            for match in pending_release_state(paragraph):
                number = first + paragraph.count("\n", 0, match.start())
                if number not in stale and (guide or release_re.search(lines[number - 1])):
                    stale[number] = (f"{relative}:{number}: contains stale release-state phrase "
                                     f"{match.group(0)!r} in ready mode")
        errors.extend(stale[number] for number in sorted(stale))


def validate_release_markdown_tokens(root: Path, release: str, errors: list[str]) -> None:
    """Ready release Markdown must not publish unfilled release-result tokens."""
    for document in sorted((root / "releases" / release).glob("*.md")):
        token = RELEASE_TOKEN_RE.search(document.read_text(encoding="utf-8"))
        if token is not None:
            errors.append(f"{document.relative_to(root).as_posix()} contains unresolved release token "
                          f"{token.group()}")


def release_notes_errors(text: str, release: str, label: str) -> list[str]:
    """The publication title and prose must describe a finished release."""
    errors: list[str] = []
    lines = text.splitlines()
    title = lines[0] if lines else ""
    release_re = re.compile(r"(?<![\w.-])" + re.escape(release) + r"(?![\w.-])")
    require(title.startswith("# ") and release_re.search(title) is not None,
            f"{label}: first line must be a Markdown title naming {release}", errors)
    token = RELEASE_TOKEN_RE.search(text)
    if token is not None:
        errors.append(f"{label}: contains unresolved release token {token[0]}")
    without_autolinks = re.sub(r"<https?://[^>\s]+>", "", text)
    placeholder = PLACEHOLDER_RE.search(without_autolinks)
    if placeholder is not None:
        errors.append(f"{label}: contains placeholder {placeholder[0]!r}")
    for first, paragraph in prose_paragraphs(lines):
        unfinished = pending_release_state(paragraph)
        unfinished += list(re.finditer(r"\b(?:draft|prepared|unreleased)\b", paragraph, re.IGNORECASE))
        for match in unfinished:
            number = first + paragraph.count("\n", 0, match.start())
            errors.append(f"{label}:{number}: contains unfinished release wording {match[0]!r}")
    return errors


def validate_release_notes(root: Path, release: str, errors: list[str]) -> None:
    if (product_version(release) or (0, 0, 0)) < (0, 20, 0):
        return
    path = root / "releases" / release / "NINFER_RELEASE_NOTES.md"
    label = path.relative_to(root).as_posix()
    if not path.is_file():
        errors.append(f"{label}: release notes are required")
        return
    errors.extend(release_notes_errors(path.read_text(encoding="utf-8"), release, label))


def validate_public_text(root: Path, errors: list[str]) -> None:
    documents = set(repository_files(root, (".md", ".ps1", ".sh")))
    # Every shipped script counts, including extensionless helpers and non-host Python tools.
    script_suffixes = tuple({path.suffix for path in (root / "scripts").rglob("*") if path.is_file()})
    documents.update(path for path in repository_files(root, script_suffixes, "scripts")
                     if path.suffix not in (".pyc", ".pyo")
                     and "__pycache__" not in path.relative_to(root / "scripts").parts)
    documents.update(repository_files(root, (".html", ".svg"), "assets"))
    documents.update(repository_files(root, (".json", ".SHA256SUMS", ".jsonl"), "releases"))
    # Dated receipts are published alongside the docs that cite them, and they are written from
    # host measurements, so they are the likeliest place for a hostname or a home directory to
    # reach the public repository. Scan them with the same rule as the prose.
    documents.update(repository_files(root, (".json",), "docs/measurements"))
    documents.update(repository_files(root, (".cast",), "docs/media"))
    for document in sorted(documents):
        source = document.read_text(encoding="utf-8")
        if document.suffix == ".py":
            try:
                parsed = ast.parse(source)
                # This exact declaration is the scan policy, not a connection or private path.
                # Nothing else in this file (or another script) receives an exemption.
                if document.relative_to(root).as_posix() == "scripts/verify_release.py":
                    for node in parsed.body:
                        if (isinstance(node, ast.Assign)
                                and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                                and node.targets[0].id == "PRIVATE_MARKERS"
                                and ast.literal_eval(node.value) == PRIVATE_MARKERS):
                            lines = source.splitlines(keepends=True)
                            lines[node.lineno - 1:node.end_lineno] = ["\n"] * (
                                node.end_lineno - node.lineno + 1)
                            source = "".join(lines)
                            parsed = ast.parse(source)
                            break
                source += "\n" + "\n".join(node.value for node in ast.walk(parsed)
                                           if isinstance(node, ast.Constant) and isinstance(node.value, str))
            except SyntaxError:
                errors.append(f"{document.relative_to(root).as_posix()} must contain valid Python")
        if document.suffix in (".json", ".jsonl"):
            try:
                values = ([json.loads(source)] if document.suffix == ".json" else
                          [json.loads(line) for line in source.splitlines() if line.strip()])
                # JSON escaping must not hide a private path from the raw-text policy.
                source += "\n" + "\n".join(text for value in values for text in walk_strings(value))
            except json.JSONDecodeError:
                pass  # Parsing belongs to the document's consumer; keep the raw scan.
        if document.suffix == ".cast":
            try:
                source += "\n" + "\n".join(text for line in source.splitlines() if line.strip()
                                           for text in walk_strings(json.loads(line)))
            except json.JSONDecodeError:
                errors.append(f"{document.relative_to(root).as_posix()} must contain valid cast JSON lines")
        for marker in PRIVATE_MARKERS:
            require(marker not in source,
                    f"{document.relative_to(root).as_posix()} contains private marker {marker!r}", errors)


ReadyPhase = Literal["draft", "candidate", "acceptance"]
READY_PHASES = ("draft", "candidate", "acceptance")


class ReadyContext(NamedTuple):
    root: Path
    release: str
    manifest: dict[str, Any]
    compatibility: dict[str, Any]
    qualification: dict[str, Any]
    blocker_items: list[Any]
    check_pins: bool
    upstream_omp: bool
    through: ReadyPhase


class ReadyCheck(NamedTuple):
    name: str
    phase: ReadyPhase
    run: Callable[[ReadyContext, list[str]], None]
    ga_only: bool = True
    flag_only: bool = False
    pin_only: bool = False
    upstream_only: bool = False
    legacy: bool = True


def ready_qualification_public_url(ctx: ReadyContext, errors: list[str]) -> None:
    qualification = ctx.manifest.get("qualification", {})
    require(qualification.get("public_url") is not None,
            "ready release requires qualification.public_url", errors)
    require_product_raw_url(
        qualification.get("public_url"), "qualification.public_url",
        f"releases/{ctx.release}/{qualification.get('summary')}", errors,
    )


def ready_external_installation(ctx: ReadyContext, errors: list[str]) -> None:
    require(ctx.manifest.get("qualification", {}).get("external_installation_passed") is True,
            "ready release requires a passing external installation", errors)
    require(ctx.qualification.get("external_installation_qualified") is True,
            "ready qualification must record the passing external installation", errors)


def ready_upstream_client_leftovers(ctx: ReadyContext, errors: list[str]) -> None:
    errors.extend(f"releases/{ctx.release}/{location}" for location in client_pin_locations(
        ctx.root / "releases" / ctx.release, historical_fork_client_pins(ctx.root, ctx.release)))


def ready_receipt_audit(ctx: ReadyContext, errors: list[str], *, final: bool = False) -> None:
    # Imported here: receipt_audit reads this module's predecessor and carried-row rules.
    from receipt_audit import ready_errors
    errors.extend(ready_errors(ctx.root, ctx.release, phase="acceptance" if final else "candidate",
                               check_pins=ctx.check_pins))


# Ready runs the complete legacy checks. Earlier phases use the same validators with only
# the inputs not yet produced excluded; no acceptance requirement becomes a warning.
READY_CHECKS = (
    ReadyCheck("ready_status", "acceptance",
               lambda c, e: require(c.manifest.get("status") == "ready",
                                    "release manifest is not ready", e), ga_only=False),
    ReadyCheck("qualification_summary", "draft",
               lambda c, e: require(c.manifest.get("qualification", {}).get("summary_sha256") is not None,
                                    "ready release requires qualification.summary_sha256", e), ga_only=False),
    ReadyCheck("qualification_public_url", "acceptance", ready_qualification_public_url, ga_only=False),
    ReadyCheck("external_installation", "acceptance", ready_external_installation, ga_only=False),
    ReadyCheck("publication_blockers", "acceptance",
               lambda c, e: require(c.blocker_items == [],
                                    "ready release must have no publication blockers", e), ga_only=False),
    ReadyCheck("validate_release_markdown_tokens", "draft",
               lambda c, e: validate_release_markdown_tokens(c.root, c.release, e)),
    ReadyCheck("validate_release_notes", "candidate",
               lambda c, e: validate_release_notes(c.root, c.release, e), legacy=False),
    ReadyCheck("validate_exact_lane_set", "draft",
               lambda c, e: validate_exact_lane_set(c.manifest, c.compatibility, c.qualification, e)),
    ReadyCheck("validate_ready_state_consistency", "draft",
               lambda c, e: validate_ready_state_consistency(
                   c.manifest, c.compatibility, c.qualification, e,
                   exclude=() if c.through == "acceptance" else COMPOSER_OWNED)),
    ReadyCheck("validate_review_ledger", "acceptance",
               lambda c, e: validate_review_ledger(c.root, c.release, c.qualification, e)),
    ReadyCheck("validate_review_subjects", "acceptance",
               lambda c, e: validate_review_subjects(
                   c.root, c.release, c.manifest, c.qualification, e), pin_only=True, legacy=False),
    ReadyCheck("validate_documented_route_acceptance", "acceptance",
               lambda c, e: validate_documented_route_acceptance(c.root, c.qualification, e)),
    ReadyCheck("validate_frozen_native_pins", "acceptance",
               lambda c, e: validate_frozen_native_pins(c.root, c.release, c.manifest, c.qualification, e)),
    ReadyCheck("validate_native_route_policy", "acceptance",
               lambda c, e: validate_native_route_policy(c.root, c.release, c.manifest, c.qualification, e)),
    ReadyCheck("validate_ga_evidence_bindings", "draft",
               lambda c, e: validate_ga_evidence_bindings(
                   c.release, c.manifest, c.compatibility, c.qualification, e,
                   pinned=c.through != "draft")),
    ReadyCheck("validate_continuation_capability", "acceptance",
               lambda c, e: validate_continuation_capability(c.root, c.release, c.compatibility, e)),
    ReadyCheck("validate_aggregate_as_of", "draft",
               lambda c, e: validate_aggregate_as_of(c.root, c.release, c.compatibility, c.qualification, e)),
    ReadyCheck("validate_manifest_tag_prose", "draft",
               lambda c, e: validate_manifest_tag_prose(c.manifest, e)),
    ReadyCheck("validate_component_provenance", "draft",
               lambda c, e: validate_component_provenance(
                   c.root, c.release, c.manifest, c.compatibility, c.qualification, e), legacy=False),
    ReadyCheck("validate_composed_component_provenance", "acceptance",
               lambda c, e: validate_component_provenance(
                   c.root, c.release, c.manifest, c.compatibility, c.qualification, e,
                   acceptance=True), legacy=False),
    ReadyCheck("validate_pinned_evidence", "candidate",
               lambda c, e: validate_pinned_evidence(
                   c.root, c.manifest, c.compatibility, c.qualification, e,
                   lane_only=c.through != "acceptance"), pin_only=True),
    # A staged audit is required from the candidate on. Composition and its two pins come
    # before the final audit, so only the explicit ready gate demands the composed-final one.
    ReadyCheck("receipt_audit", "candidate", ready_receipt_audit, legacy=False),
    ReadyCheck("receipt_audit_final", "acceptance",
               lambda c, e: ready_receipt_audit(c, e, final=True), flag_only=True, legacy=False),
    ReadyCheck("upstream_client_leftovers", "draft", ready_upstream_client_leftovers,
               ga_only=False, upstream_only=True),
    # Before acceptance the generated matrix and the prepared guide legitimately say what is
    # still pending; this is a statement about the finished release.
    ReadyCheck("validate_release_documentation", "acceptance",
               lambda c, e: validate_release_documentation(c.root, c.release, e),
               ga_only=False, flag_only=True),
    ReadyCheck("validate_markdown_links", "draft",
               lambda c, e: validate_markdown_links(
                   c.root, e, pending_release=c.release if c.through != "acceptance" else None),
               ga_only=False, legacy=False),
)


def selected_ready_checks(ctx: ReadyContext, *, flagged: bool) -> tuple[ReadyCheck, ...]:
    return tuple(row for row in READY_CHECKS
                 if (not row.ga_only or ga_release(ctx.release))
                 and (not row.flag_only or flagged)
                 and (not row.pin_only or ctx.check_pins)
                 and (not row.upstream_only or ctx.upstream_omp)
                 and READY_PHASES.index(row.phase) <= READY_PHASES.index(ctx.through))


def run_ready_checks(ctx: ReadyContext, errors: list[str], *, flagged: bool,
                     lint: bool = False) -> list[str]:
    for row in selected_ready_checks(ctx, flagged=flagged):
        first = len(errors)
        row.run(ctx, errors)
        if lint:
            errors[first:] = [f"[{row.name}] {message}" for message in errors[first:]]
    return [row.name for row in READY_CHECKS
            if READY_PHASES.index(row.phase) > READY_PHASES.index(ctx.through)]


def validate(
    root: Path,
    require_ready: bool,
    require_installable: bool = False,
    product_release: str | None = None,
    check_pins: bool = False,
    *,
    warnings: list[str] | None = None,
    lint_ready: bool = False,
    lint_metadata: dict[str, Any] | None = None,
    _production_pin_install: bool = False,
) -> tuple[dict[str, Any], list[str]]:
    selected_release = resolve_product_release(root, product_release)
    manifest_path = root / "releases" / selected_release / "manifest.json"
    manifest = load_json(manifest_path)
    errors: list[str] = []
    pin = None
    try:
        production = _production_pin_install and require_installable and manifest.get("status") == "ready"
        pin = pins.release_pin(root, manifest, production_install=production)
        if _production_pin_install and not (production and pin):
            errors.append("production pin posture requires a ready release with a requested pin")
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as error:
        errors.append(f"spec cost table admission: {error}")
    # A clone whose checkout rewrote line endings (Git for Windows installs with
    # core.autocrlf=true) fails every hash in the chain at once; name that cause first, as one
    # actionable error, instead of leaving a reader with a page of mismatches (EXP-032). The
    # signature is exact: the file's CRLF->LF bytes hash to a value the chain records while its
    # actual bytes do not. Receipts checked in with CRLF hash as checked in and are not flagged.
    recorded = set()
    for name in ("manifest.json", "qualification.json", "compatibility.json"):
        candidate = manifest_path.parent / name
        if candidate.is_file():
            recorded.update(re.findall(r"[0-9a-f]{64}", candidate.read_text(encoding="utf-8", errors="replace")))
    rewritten = []
    for path in sorted(manifest_path.parent.rglob("*.json")):
        data = path.read_bytes()
        if b"\r\n" not in data or hashlib.sha256(data).hexdigest() in recorded:
            continue
        if hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest() in recorded:
            rewritten.append(str(path.relative_to(root)))
    if rewritten:
        errors.append(
            f"{len(rewritten)} release file(s) were rewritten to CRLF at checkout (git"
            " core.autocrlf), so their bytes no longer match the recorded hashes; clone a tag"
            " that carries the repository's .gitattributes, or re-clone with"
            f" core.autocrlf=false - first: {rewritten[0]}"
        )

    require(manifest.get("schema_version") == 1, "manifest schema_version must be 1", errors)
    release = manifest.get("release")
    require(release == selected_release,
            f"manifest release must match selected release {selected_release}", errors)
    status = manifest.get("status")
    require(status in {"draft", "candidate", "ready"},
            "manifest status must be draft, candidate, or ready", errors)
    validate_release_identity_snapshots(root, selected_release, manifest, errors)
    root_authority_path = root / "compatibility.json"
    root_release = (load_json(root_authority_path).get("product_release")
                    if root_authority_path.is_file() else None)
    draft_posture = status == "draft" and root_release != selected_release
    pending_allowed = status == "draft" and not require_installable and not require_ready
    release_posture = (manifest.get("channel"), manifest.get("audience"))
    require(
        release_posture in {
            ("early-access", "invited-testers"),
            ("public", "public"),
        },
        "manifest channel and audience must form a recognized release posture",
        errors,
    )

    product = manifest.get("product", {})
    require(isinstance(product, dict), "manifest product must be an object", errors)
    profile_ref = product.get("profile") if isinstance(product, dict) else None
    require(isinstance(profile_ref, str), "manifest product.profile must be a path", errors)
    profile_path = (manifest_path.parent / profile_ref).resolve() if isinstance(profile_ref, str) else root
    if draft_posture and isinstance(profile_ref, str):
        require(profile_path.is_relative_to(root.resolve()),
                "manifest profile must stay inside the repository", errors)
        require(profile_path.is_file(), "manifest profile path must exist", errors)
        profile_path = (manifest_path.parent / "profiles" / profile_path.name).resolve()
    require(profile_path.is_relative_to(root.resolve()), "manifest profile must stay inside the repository", errors)
    require(profile_path.is_file(), "manifest profile path must exist", errors)

    qualification_ref = manifest.get("qualification", {}).get("summary")
    require(isinstance(qualification_ref, str), "manifest qualification.summary must be a path", errors)
    qualification_path = (
        manifest_path.parent / qualification_ref
    ).resolve() if isinstance(qualification_ref, str) else root
    require(qualification_path.is_relative_to(root.resolve()),
            "manifest qualification summary must stay inside the repository", errors)
    if not pending_allowed:
        require(qualification_path.is_file(), "manifest qualification summary must exist", errors)

    profile = load_json(profile_path) if profile_path.is_file() else {}
    qualification = load_json(qualification_path) if qualification_path.is_file() else {}
    require(("spec_cost_table" in qualification) == ("spec_cost_table" in manifest)
            and qualification.get("spec_cost_table") == manifest.get("spec_cost_table"),
            "qualification and manifest must bind the same spec cost table and capture", errors)
    # Published path-only gate annotations predate mandatory paired bindings.
    validate_repository_bindings(root, qualification, errors,
                                 require_hashes=(product_version(release) or (0, 0, 0)) >= (0, 15, 1))
    validate_gate_waivers(root, selected_release, manifest, qualification, errors)
    qualification_pending = pending_allowed and not qualification
    components = manifest.get("components", {})
    omp = components.get("omp", {})
    upstream_omp = omp.get("distribution_kind") == "upstream-release"
    per_model_stateful = upstream_omp and uses_per_model_stateful(omp.get("upstream_tag"))
    ninfer = components.get("ninfer", {})
    model = components.get("model", {})
    runtime = manifest.get("runtime_identity", {})
    manifest_qualification = manifest.get("qualification", {})
    family = "qwen4" if "-qwen4-5090-" in str(ninfer.get("release_tag")) else "qwen38"
    require("spec_cost_table" not in manifest or family == "qwen4",
            "only the Qwen4 RTX 5090 lane supports release pins", errors)
    validate_model_component(model, "components.model", errors, family=family)
    if not isinstance(model, dict):
        model = {}
    lane = None
    runtime_shape = {}
    model_change_pending = False
    if family == "qwen4":
        template_path = manifest_path.parent / LANE_TEMPLATE
        if template_path.is_file():
            lane = load_json(template_path)
            template_errors = lane_template_errors(lane)
            errors.extend(template_errors)
            if not template_errors:
                runtime_shape = lane_runtime(lane)
                require(all(runtime.get(key) == value for key, value in runtime_shape.items()),
                        "runtime_identity must match the release-local RTX 5090 tuning", errors)
            require(lane.get("model") == {k: v for k, v in model.items() if k != "artifact_url"}
                    and lane.get("public_model_id") == runtime.get("public_model_id"),
                    "RTX 5090 template must bind the manifest model and public ID", errors)
            template_edge = qualification.get("composition", {}).get("behavioral_qualification", {}).get("lane_template")
            require(isinstance(template_edge, dict)
                    and template_edge.get("repository_path") == f"releases/{selected_release}/{LANE_TEMPLATE}",
                    "RTX 5090 template must have a release-local qualification binding", errors)
            if pin:
                require(isinstance(template_edge, dict)
                        and template_edge.get("sha256") == pin.binding["lane_template_sha256"]
                        and lane.get("status_schema_version") == 2,
                        "spec cost capture must bind the independently verified base template", errors)
        else:
            errors.append("Qwen4 requires a release-local RTX 5090 template")
        require(not components.get("ninfer_variants") or "native_model" in components,
                "Qwen4 container must bind a separate Qwen3.8 model for native lanes", errors)
        previous = predecessor_manifest(root, selected_release)
        if requires_model_change(manifest, previous):
            model_change_pending = (pending_allowed and manifest_qualification.get("runtime_release_eligible") is False
                                    and qualification.get("status") == "pending")
            proof_present = any(f"rtx5090_model_change_{role}" in qualification.get("observed_gates", {})
                                for role in MODEL_CHANGE_FILES)
            if not model_change_pending or proof_present:
                try:
                    if previous is None:
                        raise ValueError("RTX 5090 model-change requires a ready predecessor")
                    proof = bound_model_change(root, selected_release, qualification)
                    plan = load_json(manifest_path.parent / "plan.json")
                    check_model_change(root, manifest, previous, plan, proof, candidate_pin=pin)
                except (ContractError, OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                    errors.append(f"RTX 5090 model-change admission: {error}")
    if "native_model" in components:
        validate_model_component(components["native_model"], "components.native_model", errors)
        require(components["native_model"] != model,
                "components.native_model must be omitted when it equals components.model", errors)
    native_model = effective_native_model(manifest)
    draft_clients = {}
    if draft_posture:
        snapshot_authority = load_json(manifest_path.parent / "compatibility.json")
        draft_clients = {row["id"]: row["client_distribution"]
                         for row in snapshot_authority.get("profiles", [])}
        try:
            stamp_profile(profile, selected_release, manifest, draft_clients)
        except (KeyError, ValueError, TypeError) as error:
            errors.append(f"draft posture profile projection: {error}")

    expected_profile_id = product.get("primary_profile_id") if isinstance(product, dict) else None
    installation_mode = manifest.get("installation", {}).get("mode")
    require(isinstance(expected_profile_id, str) and profile.get("profile_id") == expected_profile_id,
            "profile_id must match manifest product.primary_profile_id", errors)
    require(isinstance(installation_mode, str)
            and profile.get("installation_mode") == installation_mode,
            "profile installation_mode must match manifest installation.mode", errors)
    validate_profile_contract(profile, "profile", release, model,
                              runtime.get("public_model_id"),
                              runtime.get("deployment_profile"), errors, upstream_omp,
                              per_model_stateful=per_model_stateful, lane=lane)
    profiles: list[tuple[str, dict[str, Any]]] = [("profile", profile)]
    if pin:
        snapshots = [load_json(path) for path in (manifest_path.parent / "profiles").glob("*.json")]
        require(sorted(row.get("installation_mode", "") for row in snapshots)
                == ["manual-ssh-tunnel", "native-windows-docker-local"]
                and all(row.get("server", {}).get("spec_cost_table") == pin.binding["table"]
                        and configuration_identity(row) == runtime["configuration_sha256"] for row in snapshots),
                "both release-local route snapshots must launch the same spec cost table and configuration", errors)

    profiles_dir = manifest_path.parent / "profiles" if draft_posture else root / "profiles"
    if profiles_dir.is_dir():
        for extra_path in sorted(profiles_dir.glob("*.json")):
            if extra_path.resolve() == profile_path:
                continue
            try:
                extra_profile = load_json(extra_path)
            except ContractError as error:
                errors.append(str(error))
                continue
            if draft_posture:
                try:
                    stamp_profile(extra_profile, selected_release, manifest, draft_clients)
                except (KeyError, ValueError, TypeError) as error:
                    errors.append(f"draft posture profiles/{extra_path.name} projection: {error}")
            validate_profile_contract(extra_profile, f"profiles/{extra_path.name}", release,
                                      model, runtime.get("public_model_id"),
                                      runtime.get("deployment_profile"), errors, upstream_omp,
                                      per_model_stateful=per_model_stateful, lane=lane)
            profiles.append((f"profiles/{extra_path.name}", extra_profile))

    release_compatibility_path = manifest_path.parent / "compatibility.json"
    compatibility_path = (
        release_compatibility_path
        if release_compatibility_path.is_file()
        else root / "compatibility.json"
    )
    compatibility_matrix_path = (
        manifest_path.parent / "COMPATIBILITY.md"
        if release_compatibility_path.is_file()
        else root / "docs" / "COMPATIBILITY.md"
    )
    compatibility: dict[str, Any] = {}
    try:
        compatibility = load_authority(compatibility_path)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        errors.append(f"compatibility.json: {error}")

    validate_client_components(root, selected_release, omp, compatibility, errors)
    if pin and status == "ready":
        for row in compatibility.get("profiles", []):
            reference = row.get("acceptance_receipt") or {}
            filename = reference.get("url", "").rsplit("/", 1)[-1]
            path = manifest_path.parent / "acceptance" / filename
            try:
                digest = pins.runtime_table_digest(manifest, row["runtime"], container_only=True)
                require(path.is_file() and sha256_file(path) == reference.get("sha256"),
                        f"{row['id']}: pinned platform acceptance must bind its retained receipt", errors)
                if path.is_file():
                    pins.require_observation(load_json(path).get("live_acceptance", {}), digest, row["id"])
            except (ContractError, OSError, ValueError, TypeError, KeyError) as error:
                errors.append(f"{row['id']}: {error}")
    if runtime_shape:
        expected = {key: value for key, value in runtime_shape.items()
                    if key not in ("public_model_id", "require_origin_auth")}
        expected.update({key: lane[key] for key in
                         ("maximum_output_tokens", "minimum_disk_gib", "status_schema_version", "request_log_schema_version")})
        for row in compatibility.get("profiles", []):
            values = row.get("runtime") or {}
            require(all(values.get(key) == value for key, value in expected.items())
                    and values.get("session_checkpoints", {}).get("require_origin_auth") is True,
                    f"compatibility {row['id']} must match the release-local RTX 5090 tuning and schemas", errors)
    validate_receipt_audit(root, selected_release, errors, pin)

    # Root archives bind their platform distribution, not the manifest's primary Windows asset.
    # Historical fork archives still bind the primary component; package-only cask clients pin no archive.
    archive_keys = ("component_release_tag", "asset_url", "asset_sha256", "binary_sha256")
    for label, candidate in profiles:
        server = candidate.get("server", {})
        require(("spec_cost_table" in server) == (pin is not None)
                and server.get("spec_cost_table") == (pin.binding["table"] if pin else None),
                f"{label}: must select exactly the release's spec cost table in strict posture", errors)
        require(not any(isinstance(arg, str) and arg.split("=", 1)[0] in pins.TABLE_FLAGS
                        for arg in server.get("arguments", [])),
                f"{label}: tuning cannot override lifecycle-owned spec cost table options", errors)
        if pin:
            require(server.get("checkpoint_mount_target") == pins.CHECKPOINT_MOUNT
                    and server.get("checkpoint_seccomp_sha256") == pins.CHECKPOINT_SECCOMP_SHA256,
                    f"{label}: pinned route must retain the lifecycle checkpoint shape", errors)
        client = candidate.get("client")
        platform = {"manual-ssh-tunnel": "darwin-arm64",
                    "native-windows-docker-local": "windows-x64"}.get(
                        candidate.get("installation_mode"))
        if candidate.get("status") == "candidate":
            try:
                validate_client_distribution(client or {}, f"{label} client", platform or "")
                require((client or {}).get("distribution_kind") == "upstream-release",
                        f"{label}: client candidate must pin an upstream release", errors)
            except (ValueError, AttributeError) as error:
                errors.append(str(error))
            message = f"{label}: unqualified client candidate; documented-route requalification pending"
            require(not (require_ready or require_installable), message, errors)
            if warnings is not None:
                warnings.append(message + "; published manifest acceptance is unchanged")
            continue
        if not isinstance(client, dict) or not any(key in client for key in archive_keys):
            continue
        if upstream_omp:
            distribution = next((item.get("client_distribution", {})
                                 for item in compatibility.get("profiles", [])
                                 if OMP_PROFILE_PLATFORMS.get(item.get("id")) == platform), {})
            require("component_release_tag" not in client
                    and all(client.get(key) == distribution.get(key)
                            for key in ("asset_url", "asset_sha256", "binary_sha256")),
                    f"{label}: client archive must match {platform} compatibility distribution", errors)
        else:
            require(client.get("component_release_tag") == omp.get("component_release_tag")
                    and client.get("asset_url") == omp.get("artifact_url")
                    and client.get("asset_sha256") == omp.get("artifact_sha256")
                    and client.get("binary_sha256") == omp.get("binary_sha256"),
                    f"{label}: client archive must be the manifest's OMP component", errors)

    if compatibility:
        root_compatibility_path = root / "compatibility.json"
        if release_compatibility_path.is_file() and root_compatibility_path.is_file():
            root_matrix_path = root / "docs" / "COMPATIBILITY.md"
            if draft_posture:
                predecessor = predecessor_manifest(root, selected_release)
                predecessor_root = root / "releases" / str((predecessor or {}).get("release"))
                previous_authority = predecessor_root / "compatibility.json"
                require(previous_authority.is_file()
                        and previous_authority.read_bytes() == root_compatibility_path.read_bytes(),
                        "draft posture root compatibility authority must byte-equal the ready predecessor",
                        errors)
                previous_matrix = predecessor_root / "COMPATIBILITY.md"
                require(root_matrix_path.is_file() and previous_matrix.is_file()
                        and previous_matrix.read_bytes() == root_matrix_path.read_bytes(),
                        "draft posture root compatibility matrix must byte-equal the ready predecessor",
                        errors)
            else:
                require(sha256_file(release_compatibility_path) == sha256_file(root_compatibility_path),
                        "root and release compatibility authorities must be byte-identical", errors)
                require(root_matrix_path.is_file()
                        and compatibility_matrix_path.read_bytes() == root_matrix_path.read_bytes(),
                        "root and release compatibility matrices must be byte-identical", errors)
        require(compatibility.get("product_release") == release,
                "compatibility product_release must match the manifest", errors)
        try:
            require(compatibility_matrix_path.read_text(encoding="utf-8")
                    == render_compatibility_matrix(compatibility),
                    "generated compatibility matrix is stale", errors)
        except OSError as error:
            errors.append(f"docs/COMPATIBILITY.md: {error}")
        composition = compatibility.get("composition", {})
        require_git_sha(composition.get("lifecycle_source_commit"),
                        "compatibility composition.lifecycle_source_commit", errors)
        if not upstream_omp:
            require_git_sha(composition.get("qualification_source_commit"),
                            "compatibility composition.qualification_source_commit", errors)
            require_git_sha(composition.get("lifecycle_main_commit"),
                            "compatibility composition.lifecycle_main_commit", errors)
            require_git_sha(composition.get("lifecycle_main_tree"),
                            "compatibility composition.lifecycle_main_tree", errors)
        require_git_sha(composition.get("request_compatibility_source_commit"),
                        "compatibility composition.request_compatibility_source_commit", errors)
        require(compatibility.get("authority_id") == omp.get("compatibility_authority"),
                "OMP component must bind the checked-in compatibility authority", errors)
        require_sha(omp.get("compatibility_sha256"),
                    "components.omp.compatibility_sha256", errors)
        require(omp.get("compatibility_sha256") == sha256_file(compatibility_path),
                "OMP compatibility SHA-256 must match compatibility.json", errors)
        if omp.get("compatibility_url") is None:
            require(pending_allowed,
                    "components.omp.compatibility_url must bind the published authority", errors)
        else:
            require_product_raw_url(
                omp.get("compatibility_url"),
                "components.omp.compatibility_url",
                "compatibility.json",
                errors,
            )
        if upstream_omp:
            require(composition.get("lifecycle_repository") == UPSTREAM_OMP_REPOSITORY,
                    "OMP upstream repository must match compatibility composition", errors)
            require(composition.get("lifecycle_source_release") == (
                f"{UPSTREAM_OMP_REPOSITORY}/releases/tag/{omp.get('upstream_tag')}"
            ), "OMP upstream tag must match compatibility composition", errors)
            for key in ("lifecycle_source_commit", "request_compatibility_source_commit"):
                require(composition.get(key) == omp.get("upstream_commit"),
                        f"OMP upstream commit must match compatibility composition.{key}", errors)
            validate_upstream_client_bindings(omp, compatibility.get("profiles", []), errors)
        else:
            require(composition.get("lifecycle_source_commit") == omp.get("source_commit"),
                    "OMP source commit must match compatibility composition", errors)
            require(composition.get("qualification_source_commit") == omp.get("qualification_commit"),
                    "OMP qualification commit must match compatibility composition", errors)
            require(composition.get("lifecycle_main_commit") == omp.get("main_commit"),
                    "OMP main commit must match compatibility composition", errors)
            require(composition.get("lifecycle_generated_lock_tree") == omp.get("source_tree"),
                    "OMP source tree must match compatibility final tree", errors)
            primary_client = next(
                (item.get("client_distribution", {}) for item in compatibility.get("profiles", [])
                 if item.get("id") == "windows-docker-local"),
                {},
            )
            require(primary_client.get("archive_sha256") == omp.get("artifact_sha256"),
                    "OMP Windows artifact must match compatibility authority", errors)
            require(primary_client.get("binary_sha256") == omp.get("binary_sha256"),
                    "OMP Windows binary must match compatibility authority", errors)
            require(primary_client.get("asset_url") == omp.get("artifact_url"),
                    "OMP Windows asset URL must match compatibility authority", errors)
        for profile_item in compatibility.get("profiles", []):
            profile_id = profile_item.get("id", "<unknown>")
            profile_runtime = profile_item.get("runtime", {})
            require(profile_item.get("product_release") == release,
                    f"compatibility {profile_id} product release must match", errors)
            require(profile_runtime.get("image_reference") == ninfer.get("oci_reference"),
                    f"compatibility {profile_id} image must match the manifest", errors)
            require(profile_runtime.get("model_sha256") == model.get("artifact_sha256"),
                    f"compatibility {profile_id} model must match the manifest", errors)
            require(profile_runtime.get("configuration_sha256") == runtime.get("configuration_sha256"),
                    f"compatibility {profile_id} configuration must match the manifest", errors)
            require(profile_runtime.get("server_binary_sha256") == ninfer.get("server_binary_sha256"),
                    f"compatibility {profile_id} server must match the manifest", errors)
            client = profile_item.get("client_distribution", {})
            if upstream_omp:
                continue
            require("distribution_kind" not in client,
                    f"compatibility {profile_id} client distribution_kind must be absent "
                    "for a fork manifest", errors)
            require_git_sha(client.get("source_commit"),
                            f"compatibility {profile_id} client source", errors)
            if client.get("archive_sha256") is not None:
                require_sha(client.get("archive_sha256"),
                            f"compatibility {profile_id} client archive", errors)

        primary_receipt_path = manifest_path.parent / "qualification" / "rtx5090.json"
        primary_receipts = [
            item.get("gpu_qualification", {}).get("receipt")
            for item in compatibility.get("profiles", [])
            if isinstance(item, dict)
        ]
        if not (pending_allowed and all(receipt is None for receipt in primary_receipts)):
            require(primary_receipt_path.is_file(),
                    "primary RTX 5090 qualification receipt must exist", errors)
            primary_receipt_hashes = {
                receipt.get("sha256")
                for receipt in primary_receipts
                if isinstance(receipt, dict)
            }
            require(len(primary_receipt_hashes) == 1
                    and all(isinstance(receipt, dict) for receipt in primary_receipts),
                    "compatibility profiles must share one RTX 5090 receipt hash", errors)
            if primary_receipt_path.is_file() and len(primary_receipt_hashes) == 1:
                require(sha256_file(primary_receipt_path) == next(iter(primary_receipt_hashes)),
                        "primary RTX 5090 qualification SHA-256 must match checked-in bytes", errors)

        if qualification:
            behavioral = qualification.get("composition", {}).get("behavioral_qualification", {})
            behavioral_ref = behavioral.get("repository_path")
            behavioral_path = (root / behavioral_ref).resolve() if isinstance(behavioral_ref, str) else root
            require(isinstance(behavioral_ref, str) and behavioral_path.is_relative_to(root.resolve())
                    and behavioral_path.is_file(),
                    "behavioral qualification receipt path must resolve inside the repository", errors)
            require_sha(behavioral.get("sha256"), "behavioral qualification SHA-256", errors)
            if behavioral_path.is_file() and isinstance(behavioral.get("sha256"), str):
                require(sha256_file(behavioral_path) == behavioral.get("sha256"),
                        "behavioral qualification SHA-256 must match checked-in bytes", errors)

    validate_ninfer_variants(
        root,
        release,
        components.get("ninfer_variants", []),
        compatibility,
        native_model.get("artifact_sha256"),
        errors,
        allow_pending=pending_allowed,
    )
    validate_native_receipt_bindings(manifest, qualification, errors)
    for variant in compatibility.get("runtime_variants", []):
        # Historical authorities predate explicit model rows. Split-model releases
        # must publish them, and any row that includes them must bind all three.
        fields = {"model_url": "artifact_url", "model_bytes": "artifact_bytes",
                  "model_sha256": "artifact_sha256"}
        if "native_model" in components or any(key in variant for key in fields):
            for key, component_key in fields.items():
                require(variant.get(key) == native_model.get(component_key),
                        f"compatibility {variant['id']} {key} must match the effective native model",
                        errors)

    for key in ("upstream_commit", "source_commit"):
        require_git_sha(ninfer.get(key), f"components.ninfer.{key}", errors)
    if upstream_omp:
        validate_upstream_omp_component(omp, errors)
    else:
        require("distribution_kind" not in omp,
                "components.omp.distribution_kind must be absent for a fork component", errors)
        require_git_sha(omp.get("upstream_commit"), "components.omp.upstream_commit", errors)
        require_git_sha(omp.get("source_commit"), "components.omp.source_commit", errors)
        require_git_sha(omp.get("qualification_commit"), "components.omp.qualification_commit", errors)
        require_git_sha(omp.get("main_commit"), "components.omp.main_commit", errors)
        require_git_sha(omp.get("source_tree"), "components.omp.source_tree", errors)
        omp_release_id = omp.get("release_id")
        omp_release_match = (
            OMP_RELEASE_ID_RE.fullmatch(omp_release_id)
            if isinstance(omp_release_id, str)
            else None
        )
        require(omp_release_match is not None,
                "components.omp.release_id must be a cross-platform preview or beta identity",
                errors)
        if omp_release_match is not None:
            omp_version = omp_release_match.group("version")
            require(omp.get("upstream_tag") == f"v{omp_version}",
                    "OMP release ID version must match upstream_tag", errors)
            require(omp.get("distribution_version") == omp_release_id,
                    "OMP distribution version must equal release_id", errors)
            require(omp.get("component_release_tag") == f"omp-{omp_release_id}",
                    "OMP component tag must derive from release_id", errors)
        omp_platform = omp.get("platform")
        require(omp_platform == "windows-x64",
                "ready OMP primary platform must be windows-x64", errors)
        expected_omp_artifact_name = (
            f"omp-{omp_release_match.group('version')}-{omp_platform}.tar.gz"
            if omp_release_match is not None and isinstance(omp_platform, str)
            else None
        )
        require(omp.get("artifact_name") == expected_omp_artifact_name,
                "OMP artifact name must bind release version and primary platform", errors)
        require(omp.get("component_repository") == "https://github.com/alphastorm/homebrew-omp",
                "OMP component repository must be alphastorm/homebrew-omp", errors)
        require(omp.get("source_repository") == expected_omp_source_repository(release),
                "OMP source repository must match the release's public-source policy", errors)
        require(isinstance(omp.get("component_release_id"), int)
                and omp.get("component_release_id", 0) > 0,
                "OMP component_release_id must be positive", errors)
        require(isinstance(omp.get("artifact_release_id"), int)
                and omp.get("artifact_release_id", 0) > 0,
                "OMP artifact_release_id must be positive", errors)
        require(omp.get("component_release_id") == omp.get("artifact_release_id"),
                "OMP component and artifact release IDs must match", errors)
        require(isinstance(omp.get("artifact_asset_id"), int)
                and omp.get("artifact_asset_id", 0) > 0,
                "OMP artifact_asset_id must be positive", errors)
        require(isinstance(omp.get("artifact_published"), bool),
                "OMP artifact_published must be boolean", errors)
        require_sha(omp.get("artifact_sha256"), "components.omp.artifact_sha256", errors)
        require_sha(omp.get("binary_sha256"), "components.omp.binary_sha256", errors)
        require(isinstance(omp.get("artifact_bytes"), int) and omp.get("artifact_bytes", 0) > 0,
                "OMP artifact_bytes must be positive", errors)
        omp_artifact_url = omp.get("artifact_url")
        require_https(omp_artifact_url, "components.omp.artifact_url", errors, nullable=True)
        if isinstance(omp_artifact_url, str):
            parsed_omp_url = urlparse(omp_artifact_url)
            omp_asset_path_match = OMP_ASSET_DOWNLOAD_RE.fullmatch(parsed_omp_url.path)
            require(
                parsed_omp_url.scheme == "https"
                and parsed_omp_url.netloc == "github.com"
                and omp_asset_path_match is not None
                and omp_asset_path_match.group("tag") == omp.get("component_release_tag")
                and omp_asset_path_match.group("name") == omp.get("artifact_name")
                and parsed_omp_url.params == ""
                and parsed_omp_url.query == ""
                and parsed_omp_url.fragment == "",
                "OMP artifact URL must bind the public component tag and artifact name",
                errors,
            )
    for key in ("source_archive_sha256", "server_binary_sha256"):
        require_sha(ninfer.get(key), f"components.ninfer.{key}", errors,
                    nullable=pending_allowed)
    if (product_version(release) or (0, 0, 0)) >= (0, 20, 0):
        validate_component_tag_bindings(root, release, manifest, errors)
    else:
        require(isinstance(ninfer.get("release_tag"), str)
                and HISTORICAL_NINFER_RELEASE_TAG_RE.fullmatch(ninfer["release_tag"]) is not None,
                "components.ninfer.release_tag is invalid", errors)
    require_sha(runtime.get("configuration_sha256"),
                "runtime_identity.configuration_sha256", errors,
                nullable=pending_allowed)

    require(model.get("artifact_sha256") == profile.get("model", {}).get("artifact_sha256"),
            "profile and manifest model hashes must match", errors)
    require(qualification_pending or model.get("artifact_sha256") == qualification.get("runtime_identity", {}).get("model_artifact_sha256"),
            "qualification and manifest model hashes must match", errors)
    require(qualification_pending or ninfer.get("source_commit") == qualification.get("runtime_identity", {}).get("release_source_commit"),
            "qualification and manifest NInfer source commits must match", errors)
    require(qualification_pending or ninfer.get("server_binary_sha256") == qualification.get("runtime_identity", {}).get("release_server_binary_sha256"),
            "qualification and manifest NInfer binary hashes must match", errors)
    local_packaging = qualification.get("composition", {}).get("local_release_packaging", {})
    require(qualification_pending or local_packaging.get("status") == "passed",
            "qualification must record passing local release packaging", errors)
    require(qualification_pending or isinstance(local_packaging.get("published"), bool),
            "qualification local release packaging must record publication state", errors)
    require(qualification_pending or local_packaging.get("release_source_commit") == ninfer.get("source_commit"),
            "local packaging and manifest NInfer source commits must match", errors)
    require(qualification_pending or local_packaging.get("release_server_binary_sha256") == ninfer.get("server_binary_sha256"),
            "local packaging and manifest NInfer binary hashes must match", errors)
    require(qualification_pending or ninfer.get("oci_manifest_digest") == local_packaging.get("oci_manifest_digest"),
            "local packaging and manifest OCI digests must match", errors)
    require(qualification_pending or ninfer.get("sbom_sha256") == local_packaging.get("sbom_sha256"),
            "local packaging and manifest SBOM hashes must match", errors)
    oci_manifest_digest = ninfer.get("oci_manifest_digest")
    if oci_manifest_digest is None:
        require(pending_allowed, "NInfer OCI manifest digest is absent", errors)
    else:
        require(isinstance(oci_manifest_digest, str)
                and OCI_DIGEST_RE.fullmatch(oci_manifest_digest) is not None,
                "NInfer OCI manifest digest must be sha256:<64 hex>", errors)
    require_sha(ninfer.get("sbom_sha256"), "components.ninfer.sbom_sha256", errors,
                nullable=pending_allowed)
    require(qualification_pending or runtime.get("configuration_sha256") == qualification.get("runtime_identity", {}).get("configuration_sha256"),
            "qualification and manifest configuration hashes must match", errors)
    require(qualification_pending or qualification.get("release") == release,
            "qualification release must match manifest", errors)
    require(qualification_pending or model_change_pending or qualification.get("status") == "runtime-release-eligible",
            "qualification must record runtime-release-eligible", errors)
    require(qualification_pending or qualification.get("publication_authorized") is False,
            "checked-in qualification must not grant publication authority", errors)
    external_acceptance = qualification.get("composition", {}).get("external_installation_acceptance", {})
    external_status = "passed"
    acceptance_ref = external_acceptance.get("repository_path")
    acceptance_path = (
        (root / acceptance_ref).resolve()
        if isinstance(acceptance_ref, str)
        else root
    )
    acceptance_inside_repository = (
        isinstance(acceptance_ref, str)
        and acceptance_path.is_relative_to(root.resolve())
    )
    acceptance_subject: dict[str, Any] = {}
    if isinstance(acceptance_ref, str) and (
        qualification.get("external_installation_qualified") is True
        or ga_release(release)
    ):
        require(acceptance_inside_repository,
                "external acceptance path must stay inside the repository", errors)
        require(acceptance_path.is_file(), "external acceptance receipt must exist", errors)
        if acceptance_inside_repository and acceptance_path.is_file():
            acceptance_subject = load_json(acceptance_path)
            waived = composed_native_waivers(root, release, qualification, acceptance_subject, errors)
            if waived:
                external_status = "waived-by-founder"
            if ga_release(release):
                require(
                    acceptance_subject.get("release") == release,
                    "external acceptance receipt release must match manifest release",
                    errors,
                )
                require(
                    acceptance_subject.get("status") == external_status,
                    "external acceptance receipt status must be passed",
                    errors,
                )
                require(
                    acceptance_subject.get("compatibility_authority")
                    == omp.get("compatibility_authority"),
                    "external acceptance receipt compatibility_authority must match manifest",
                    errors,
                )
                require(
                    acceptance_subject.get("compatibility_sha256")
                    == omp.get("compatibility_sha256"),
                    "external acceptance receipt compatibility_sha256 must match manifest",
                    errors,
                )

    if qualification.get("external_installation_qualified") is True:
        require(external_acceptance.get("status") == external_status,
                "external installation acceptance must pass", errors)
        require(isinstance(acceptance_ref, str),
                "external acceptance repository_path must be present", errors)
        require_sha(external_acceptance.get("sha256"),
                    "external acceptance SHA-256", errors)
        if (
            acceptance_inside_repository
            and acceptance_path.is_file()
            and isinstance(external_acceptance.get("sha256"), str)
        ):
            require(sha256_file(acceptance_path) == external_acceptance.get("sha256"),
                    "external acceptance SHA-256 must match receipt bytes", errors)
        platform_rows = acceptance_subject.get("platform_receipts", [])
        require(isinstance(platform_rows, list),
                "external acceptance platform_receipts must be an array", errors)
        platform_hashes = {
            row.get("profile"): row.get("sha256")
            for row in platform_rows
            if isinstance(row, dict)
        } if isinstance(platform_rows, list) else {}
        expected_platform_hashes = {
            profile_item.get("id"): profile_item.get("acceptance_receipt", {}).get("sha256")
            for profile_item in compatibility.get("profiles", [])
            if isinstance(profile_item, dict)
        }
        require(len(platform_hashes) == len(platform_rows),
                "external acceptance platform receipts are duplicated or malformed", errors)
        require(platform_hashes == expected_platform_hashes,
                "external acceptance platform receipt hashes must match compatibility", errors)
        for profile_id, digest in platform_hashes.items():
            require_sha(digest, f"external acceptance {profile_id} SHA-256", errors)
        require_product_raw_url(
            external_acceptance.get("public_url"),
            "external acceptance public_url",
            str(external_acceptance.get("repository_path")),
            errors,
        )
        require(external_acceptance.get("component_release_tag") == omp.get(
                    "upstream_tag" if upstream_omp else "component_release_tag"),
                "external acceptance component tag must match manifest", errors)
        require(external_acceptance.get("windows_asset_sha256") == omp.get("artifact_sha256"),
                "external acceptance Windows archive must match manifest", errors)
        require(external_acceptance.get("windows_binary_sha256") == omp.get("binary_sha256"),
                "external acceptance Windows binary must match manifest", errors)
        require(external_acceptance.get("compatibility_authority") == omp.get("compatibility_authority"),
                "external acceptance compatibility authority must match manifest", errors)
        require(external_acceptance.get("compatibility_sha256") == omp.get("compatibility_sha256"),
                "external acceptance compatibility SHA-256 must match manifest", errors)
        for key in ("tools", "vision", "stateful_resume", "fail_closed", "runtime_incumbent_restored"):
            require(external_acceptance.get(key) is True,
                    f"external acceptance must pass {key}", errors)

    expected_summary_sha = manifest_qualification.get("summary_sha256")
    require_sha(expected_summary_sha, "qualification.summary_sha256", errors, nullable=True)
    if isinstance(expected_summary_sha, str) and qualification_path.is_file():
        require(sha256_file(qualification_path) == expected_summary_sha,
                "qualification.summary_sha256 does not match qualification.json", errors)

    for label, document in (("manifest", manifest), ("profile", profile), ("qualification", qualification)):
        for text in walk_strings(document):
            for marker in PRIVATE_MARKERS:
                require(marker not in text, f"{label} contains private marker {marker!r}", errors)
            require(PLACEHOLDER_RE.search(text) is None,
                    f"{label} contains placeholder text: {text!r}", errors)

    publication = manifest.get("publication", {})
    blockers = publication.get("blockers")
    require(isinstance(blockers, list), "publication.blockers must be an array", errors)
    blocker_items = blockers if isinstance(blockers, list) else []
    require(publication.get("authorized") is False,
            "checked-in candidate manifest must not grant publication authority", errors)

    if status in {"draft", "candidate"}:
        require(bool(blocker_items),
                f"a {status} manifest must enumerate publication blockers", errors)

    if require_installable:
        require(status in {"candidate", "ready"},
                "release manifest is not installable", errors)

    if "spec_cost_table" in manifest or uses_qwen4_long_context(runtime) or (ga_release(release) and
            (status in {"candidate", "ready"} or require_installable or require_ready)):
        validate_launch_identity(manifest, profiles, manifest_path.parent / "qualification" / "rtx5090.json", errors)
    if status in {"candidate", "ready"} or require_installable or require_ready:
        if ga_release(release):
            validate_client_profile_predicates(compatibility, errors)
        installable_values = {
            "components.omp.distribution_version": omp.get("distribution_version"),
            "components.omp.platform": omp.get("platform"),
            "components.omp.source_commit": omp.get("source_commit"),
            "components.omp.qualification_commit": omp.get("qualification_commit"),
            "components.omp.main_commit": omp.get("main_commit"),
            "components.omp.source_tree": omp.get("source_tree"),
            "components.omp.component_release_tag": omp.get("component_release_tag"),
            "components.omp.component_release_id": omp.get("component_release_id"),
            "components.omp.artifact_name": omp.get("artifact_name"),
            "components.omp.artifact_url": omp.get("artifact_url"),
            "components.omp.artifact_release_id": omp.get("artifact_release_id"),
            "components.omp.artifact_asset_id": omp.get("artifact_asset_id"),
            "components.omp.artifact_published": omp.get("artifact_published"),
            "components.omp.artifact_bytes": omp.get("artifact_bytes"),
            "components.omp.artifact_sha256": omp.get("artifact_sha256"),
            "components.omp.binary_sha256": omp.get("binary_sha256"),
            "components.omp.compatibility_sha256": omp.get("compatibility_sha256"),
            "components.ninfer.oci_reference": ninfer.get("oci_reference"),
            "components.ninfer.oci_manifest_digest": ninfer.get("oci_manifest_digest"),
            "components.ninfer.sbom_url": ninfer.get("sbom_url"),
            "components.ninfer.sbom_sha256": ninfer.get("sbom_sha256"),
        }
        if upstream_omp:
            for key in ("source_commit", "qualification_commit", "main_commit", "source_tree",
                        "component_release_tag", "component_release_id"):
                del installable_values[f"components.omp.{key}"]
        for label, value in installable_values.items():
            require(value is not None, f"installable release requires {label}", errors)
        require(omp.get("artifact_published") is True,
                "installable release requires a published OMP artifact", errors)
        require(local_packaging.get("published") is True,
                "installable release requires published NInfer packaging", errors)
        require(isinstance(ninfer.get("oci_reference"), str)
                and "@sha256:" in ninfer.get("oci_reference", ""),
                "ready NInfer OCI reference must be digest-pinned", errors)
        oci_repository = ninfer.get("oci_repository", "ghcr.io/alphastorm/ninfer")
        require(oci_repository in {
                    "ghcr.io/alphastorm/ninfer",
                    "ghcr.io/alphastorm/ninfer-runtime",
                },
                "NInfer OCI repository is not an approved public runtime repository", errors)
        require(ninfer.get("oci_reference")
                == f"{oci_repository}@{ninfer.get('oci_manifest_digest')}",
                "NInfer OCI reference must exactly bind its manifest digest", errors)
        require_https(ninfer.get("sbom_url"), "components.ninfer.sbom_url", errors, nullable=True)

    if status == "candidate":
        require(any(isinstance(item, str) and "external-install" in item.lower()
                    for item in blocker_items),
                "candidate manifest must retain the external-install blocker", errors)
        require(manifest_qualification.get("external_installation_passed") is False,
                "candidate manifest must not claim external installation passed", errors)
        require(qualification.get("external_installation_qualified") is False,
                "candidate qualification must not claim external installation passed", errors)

    through: ReadyPhase = ("acceptance" if status == "ready" or require_ready
                           else "candidate" if status == "candidate" else "draft")
    context = ReadyContext(root, selected_release, manifest, compatibility, qualification,
                           blocker_items, check_pins, upstream_omp, through)
    if status == "ready" or require_ready or lint_ready:
        skipped = run_ready_checks(context, errors, flagged=require_ready or lint_ready, lint=lint_ready)
        if lint_metadata is not None:
            lint_metadata.update(lint_phase=through, skipped_checks=skipped)
    else:
        if require_installable:
            validate_component_provenance(root, selected_release, manifest, compatibility, qualification, errors)
        next(row for row in READY_CHECKS if row.name == "validate_markdown_links").run(context, errors)
        if upstream_omp and warnings is not None:
            ready_upstream_client_leftovers(context, warnings)

    validate_receipt_classes(root, manifest_path.parent,
                            [manifest, qualification, compatibility], errors)
    validate_public_text(root, errors)

    return manifest, errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--release", help="product release directory; defaults to compatibility.json")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--require-installable", action="store_true")
    mode.add_argument("--require-ready", action="store_true")
    mode.add_argument("--lint-ready", action="store_true",
                      help="run ready checks whose inputs exist at the manifest's current phase")
    parser.add_argument("--check-pins", action="store_true",
                        help="with --require-ready or --lint-ready: every pinned raw evidence URL whose commit is "
                             "in local git history must serve exactly its recorded SHA-256 "
                             "and be an ancestor of HEAD "
                             "(the final gate of the pin dance; needs full history)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.check_pins and not (args.require_ready or args.lint_ready):
        parser.error("--check-pins requires --require-ready or --lint-ready")

    warnings: list[str] = []
    lint_metadata: dict[str, Any] = {}
    try:
        manifest, errors = validate(
            args.root.resolve(),
            args.require_ready,
            args.require_installable,
            args.release,
            check_pins=args.check_pins,
            warnings=warnings,
            lint_ready=args.lint_ready,
            lint_metadata=lint_metadata,
        )
    except ContractError as error:
        errors = [str(error)]
        manifest = {}

    result = {
        "release": manifest.get("release"),
        "status": manifest.get("status"),
        "valid": not errors,
        "errors": errors,
    }
    if args.lint_ready:
        result.update(lint_metadata)
    if warnings:
        result["warnings"] = warnings
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        for warning in warnings:
            print(f"warning: {warning}", file=sys.stderr)
    if not args.json and errors:
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
    elif not args.json:
        print(f"valid {result['release']} manifest ({result['status']})")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
