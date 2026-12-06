"""Release-local DFlash2 pin assets and the engine's measured startup contract."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
from typing import Callable

from release_profiles import LANE_TEMPLATE

FORMAT = "ninfer.speculative-cost.v4"
LIMIT = 8192
MOUNT_TARGET = "/run/ninfer/spec-cost"
TABLE_NAME = "table.json"  # Filename in the engine's dedicated mount and capture output.
PIN_DIRECTORY = "spec-cost"
TABLE_ASSET = f"{PIN_DIRECTORY}/rtx5090.table"  # JSON, but a runtime input, not a receipt.
CAPTURE_ASSET = f"{PIN_DIRECTORY}/rtx5090-capture.json"
REFERENCE = "ghcr.io/alphastorm/ninfer-runtime@"
CHECKPOINT_MOUNT = "/checkpoints-v013"
CHECKPOINT_SECCOMP_SHA256 = "3b7bf1e9fa71bfd8ed536c8aaaa2d40e4f133a0c853d226efd9b9e4966dd1506"
TABLE_FLAGS = {"--spec-cost-table", "--spec-cost-table-sha256", "--spec-cost-table-on-refusal",
               "--save-spec-cost-table"}
PIN_FIELDS = {"spec_cost_table_sha256", "spec_cost_capture_sha256", "lane_template_sha256"}
OUTCOME_FIELDS = {"state", "on_refusal", "expected_sha256", "loaded_sha256", "refusal_reason", "costs_pinned"}
REFUSALS = {"table_unavailable", "digest_mismatch", "unsupported_format", "invalid_table",
            "profile_mismatch", "unattested_rank", "unattested_build", "unattested_disk",
            "unattested_transport"}


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def is_sha(value, digits=64) -> bool:
    return isinstance(value, str) and len(value) == digits and re.fullmatch(r"[a-f0-9]+", value) is not None


def require(condition, message):
    if not condition:
        raise ValueError(message)


def object_pairs(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON field in spec cost pin")
    return result


def decode(raw: bytes) -> dict:
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=object_pairs)
    require(isinstance(value, dict), "spec cost pin must be a JSON object")
    return value


def bounded_bytes(path: Path) -> bytes:
    # Do not block on a non-regular file, follow a symlink or read unbounded bytes.
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) |
                 getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("spec cost pin file must be regular")
        return stream.read(LIMIT)


def table_key(raw: bytes) -> str:
    require(0 < len(raw) < LIMIT, f"spec cost table size must be under {LIMIT} bytes")
    table = decode(raw)
    require(set(table) == {"format", "key", "weights"} and table["format"] == FORMAT,
            f"spec cost table must have format {FORMAT} and only key and weights")
    require(is_sha(table["key"]), "spec cost table key must be a lowercase SHA-256")
    weights = table["weights"]
    require(isinstance(weights, list) and len(weights) == 16, "spec cost table must have 16 weights")
    for weight in weights:
        try:
            valid = type(weight) in (int, float) and math.isfinite(weight) and weight >= 0
        except OverflowError:
            valid = False
        require(valid, "spec cost table weights must be finite nonnegative numbers")
    return table["key"]


def strict_outcome(digest: str) -> dict:
    return {"state": "loaded", "on_refusal": "error", "expected_sha256": digest,
            "loaded_sha256": digest, "refusal_reason": None, "costs_pinned": True}


def runtime_table_digest(manifest: dict, runtime: dict, *, container_only: bool = False) -> str | None:
    """The product pin belongs to the exact container runtime, not its client's profile label."""
    if "spec_cost_table" not in manifest:
        return None
    components = manifest["components"]
    matches = (runtime["server_binary_sha256"] == components["ninfer"]["server_binary_sha256"]
               and runtime["configuration_sha256"] == manifest["runtime_identity"]["configuration_sha256"]
               and runtime["model_sha256"] == components["model"]["artifact_sha256"])
    require(matches or not container_only, "selected runtime does not match the pinned RTX 5090 container")
    if not matches:
        return None
    digest = manifest["spec_cost_table"]["table"]["sha256"]
    require(is_sha(digest), "requested spec cost table must bind an expected SHA-256")
    return digest


def observe(value, expected: str | None, policy: str = "error", *, capture: bool = False) -> dict | None:
    """Check authenticated engine status; project only the public, stable fields."""
    if value is None and expected is None and not capture:
        return None  # Historical unpinned engine.
    require(isinstance(value, dict) and OUTCOME_FIELDS <= value.keys(),
            "authenticated status omitted spec cost table outcome")
    outcome = {key: value[key] for key in OUTCOME_FIELDS}
    pinned, state, reason, loaded = (outcome[key] for key in
                                    ("costs_pinned", "state", "refusal_reason", "loaded_sha256"))
    request_ok = outcome["on_refusal"] == policy and outcome["expected_sha256"] == expected
    if capture:
        valid = (state == "captured" and pinned is True and reason is None and loaded is None
                 and value.get("calibrated") is True)
    elif expected is None:
        valid = state == "unpinned" and pinned is False and reason is None and loaded is None
    else:
        valid = (state == "loaded" and pinned is True and loaded == expected and reason is None
                 and value.get("calibrated") is False)
        if policy == "adaptive" and state == "degraded":
            # A healthy adaptive startup may exhaust its budget without finding timing anchors.
            valid = (pinned is False and loaded is None and isinstance(reason, str) and reason in REFUSALS
                     and type(value.get("calibrated")) is bool)
    require(request_ok and valid, f"authenticated spec cost table did not satisfy {policy} startup")
    return outcome


def require_observation(document: dict, digest: str | None, label: str) -> None:
    """Public qualification never accepts degraded, captured, adaptive, or unsolicited outcomes."""
    if digest is None:
        require("spec_cost_table" not in document, f"{label}: unsolicited spec cost table outcome")
        return
    outcome = document.get("spec_cost_table")
    require(outcome == strict_outcome(digest) and outcome["costs_pinned"] is True,
            f"{label}: spec cost table must be strictly loaded with the expected active SHA-256")


def require_route_restart(receipt: dict, manifest: dict, lane: str) -> None:
    """Only the Mac runner records the scripted restart of the pinned container."""
    digest = (manifest.get("spec_cost_table", {}).get("table", {}).get("sha256")
              if lane == "rtx5090-macos-client" else None)
    require_observation(receipt, digest, f"{lane} documented restart")


def subject_pin(binding: dict | None) -> dict:
    if binding is None:
        return {}
    return {"spec_cost_table_sha256": binding["table"]["sha256"],
            "spec_cost_capture_sha256": binding["capture"]["sha256"],
            "lane_template_sha256": binding["lane_template_sha256"]}


def capture_subject(release, image, source, binary, model, model_id, lane_sha, hardware_id) -> dict:
    return {"artifact_type": "omp_ninfer_spec_cost_capture", "schema_version": 1,
            "release": release, "image_reference": image, "image_digest": image.removeprefix(REFERENCE),
            "source_commit": source, "binary_sha256": binary, "model_artifact_sha256": model,
            "model_id": model_id, "lane_template_sha256": lane_sha, "hardware_id_sha256": hardware_id}


def capture_identity(manifest: dict, lane_sha: str, hardware_id: str) -> dict:
    engine, model = (manifest["components"][name] for name in ("ninfer", "model"))
    identity = capture_subject(manifest["release"], engine["oci_reference"], engine["source_commit"],
                               engine["server_binary_sha256"], model["artifact_sha256"],
                               manifest["runtime_identity"]["public_model_id"], lane_sha, hardware_id)
    require(identity["image_digest"] == engine.get("oci_manifest_digest"),
            "spec cost capture image digest differs from the manifest")
    return identity


def check_capture(receipt: dict, identity: dict, table_sha: str, key: str | None) -> None:
    expected = {**identity, "format": FORMAT, "key": receipt.get("key"), "table_sha256": table_sha}
    require(identity["schema_version"] == 1 and type(receipt.get("schema_version")) is int
            and receipt == expected and is_sha(receipt["key"])
            and (key is None or receipt["key"] == key),
            "spec cost capture receipt differs from release, image, model, base template, GPU custody or table")
    require(identity["image_reference"] == REFERENCE + identity["image_digest"]
            and identity["image_digest"].startswith("sha256:") and is_sha(identity["image_digest"][7:])
            and is_sha(identity["source_commit"], 40) and identity["model_id"] == "q4-ninfer"
            and all(is_sha(identity[field]) for field in ("binary_sha256", "model_artifact_sha256",
                                                         "lane_template_sha256", "hardware_id_sha256")),
            "spec cost capture must bind an immutable RTX 5090 Qwen4 subject")


def pin_binding(manifest: dict, lane_raw: bytes, table_raw: bytes, receipt_raw: bytes) -> dict:
    release = manifest["release"]
    cap = decode(receipt_raw)
    lane_sha, table_sha = sha256(lane_raw), sha256(table_raw)
    hardware = cap["hardware_id_sha256"]
    check_capture(cap, capture_identity(manifest, lane_sha, hardware), table_sha, table_key(table_raw))
    return {"table": {"path": f"releases/{release}/{TABLE_ASSET}", "sha256": table_sha},
            "capture": {"repository_path": f"releases/{release}/{CAPTURE_ASSET}", "sha256": sha256(receipt_raw)},
            "lane_template_sha256": lane_sha, "hardware_id_sha256": hardware}


@dataclass(frozen=True)
class TableSource:
    raw: bytes | None
    refusal: str | None


def table_source(path: Path, expected: str) -> TableSource:
    try:
        raw = bounded_bytes(path)
    except FileNotFoundError:
        return TableSource(None, "table_unavailable")
    if len(raw) >= LIMIT:
        return TableSource(None, "invalid_table")
    if sha256(raw) != expected:
        return TableSource(raw, "digest_mismatch")
    return TableSource(raw, None)


@dataclass(frozen=True)
class ReleasePin:
    binding: dict
    source: TableSource

    @property
    def digest(self) -> str:
        return self.binding["table"]["sha256"]


def release_pin(root: Path, manifest: dict, read: Callable[[Path], bytes] = Path.read_bytes, *,
                production_install: bool = False) -> ReleasePin | None:
    """Verify release-local authorities. Only a production install classifies local table drift."""
    prefix = f"releases/{manifest['release']}"
    directory = root / prefix / PIN_DIRECTORY
    require(directory.resolve() == root.resolve() / prefix / PIN_DIRECTORY, "spec cost directory must be release-local")
    if "spec_cost_table" not in manifest:
        require(not directory.exists(), "unrequested release-local spec cost files")
        return None
    binding = manifest["spec_cost_table"]
    require(isinstance(binding, dict) and set(binding) == {
        "table", "capture", "lane_template_sha256", "hardware_id_sha256"},
        "invalid release spec cost table binding")
    table, capture = root / prefix / TABLE_ASSET, root / prefix / CAPTURE_ASSET
    lane = root / prefix / LANE_TEMPLATE
    for label, path, key in (("table", table, "path"), ("capture", capture, "repository_path")):
        edge = binding[label]
        require(isinstance(edge, dict) and set(edge) == {key, "sha256"}
                and edge[key] == path.relative_to(root).as_posix() and is_sha(edge["sha256"]),
                f"spec cost {label} must bind its exact release-local path and SHA-256")
    require(not any(p.is_symlink() for p in (table, capture, lane)) and directory.is_dir()
            and {p.name for p in directory.iterdir()} <= {table.name, capture.name},
            "spec cost directory must contain only its dedicated regular table and capture receipt")
    cap_raw = read(capture)
    lane_sha = sha256(read(lane))
    require(sha256(cap_raw) == binding["capture"]["sha256"] and lane_sha == binding["lane_template_sha256"],
            "spec cost capture or base template SHA-256 differs from its bound bytes")
    source = table_source(table, binding["table"]["sha256"])
    require(source.refusal is None or production_install, f"spec cost table refused: {source.refusal}")
    key = table_key(source.raw) if source.refusal is None else None
    check_capture(decode(cap_raw), capture_identity(manifest, lane_sha, binding["hardware_id_sha256"]),
                  binding["table"]["sha256"], key)
    return ReleasePin(binding, source)
