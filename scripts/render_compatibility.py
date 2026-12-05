#!/usr/bin/env python3
"""Render the public client support matrix from compatibility.json."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_io import atomic_write

PROFILE_IDS = (
    "darwin-remote-ssh",
    "windows-docker-local",
    "linux-docker-local",
)
RUNTIME_VARIANT_IDS = (
    "rtx3090-windows-native",
    "rtx4090-windows-native",
)
# Component tag and package-name shapes per native lane. The exact values a release binds live
# in its manifest; the verifier requires the authority's rows to equal that manifest.
HISTORICAL_RUNTIME_VARIANT_RELEASE_TAG_RES = {
    "rtx3090-windows-native": re.compile(
        r"^v(?:0\.2\.0-qwen38-3090-beta\.[1-9][0-9]*|0\.3\.0-qwen38-3090\.1|0\.2\.2-qwen38-3090-beta\.[1-9][0-9]*|0\.2\.[345]-qwen38-3090-beta\.[1-9][0-9]*|0\.6\.[0123]-qwen38-3090-beta\.[1-9][0-9]*|0\.[78]\.0-qwen38-3090-beta\.[1-9][0-9]*)$"
    ),
    "rtx4090-windows-native": re.compile(
        r"^v(?:0\.2\.0-qwen38-4090-beta\.[1-9][0-9]*|0\.3\.1-qwen38-4090-mtp3\.[1-9][0-9]*|0\.2\.[0-3]-qwen38-4090-durable\.[1-9][0-9]*|0\.6\.(?:[0-9]|10|11)-qwen38-4090-beta\.[1-9][0-9]*|0\.[78]\.0-qwen38-4090-beta\.[1-9][0-9]*)$"
    ),
}
HISTORICAL_RUNTIME_VARIANT_PACKAGE_NAME_RES = {
    "rtx3090-windows-native": re.compile(
        r"^ninfer-rtx3090-omp-v(?:0\.2\.0-windows-x86_64-cuda12\.8|"
        r"0\.2\.1-beta\.1-windows-x86_64-cuda13\.3|"
        r"0\.2\.2-beta\.1-windows-x86_64-cuda13\.3|"
        r"0\.2\.[345]-beta\.1-windows-x86_64-cuda13\.3)-rtx3090\.tar\.gz$"
        r"|^ninfer-rtx3090-native-v(?:0\.6\.[0123]|0\.[78]\.0)-beta\.[1-9][0-9]*-windows-x86_64-cuda13\.3-rtx3090\.tar\.gz$"
    ),
    "rtx4090-windows-native": re.compile(
        r"^ninfer-4090-qwen38-v(?:0\.[12]\.0|0\.2\.[1-3])-win-x64\.zip$"
        r"|^ninfer-rtx4090-native-v(?:0\.6\.(?:[0-9]|10|11)|0\.[78]\.0)-beta\.[1-9][0-9]*-windows-x86_64-cuda13\.3-rtx4090\.tar\.gz$"
    ),
}
RUNTIME_COMPONENT_TAG_RES = {
    component: re.compile(
        rf"^v[0-9]+\.[0-9]+\.[0-9]+-{family}-{gpu}-beta\.[1-9][0-9]*$")
    for component, gpu, family in (("rtx5090-container", "5090", "qwen(?:38|4)"),
                                   ("rtx3090-windows-native", "3090", "qwen38"),
                                   ("rtx4090-windows-native", "4090", "qwen38"))
}
RUNTIME_VARIANT_PACKAGE_SHAPES = {
    component: re.compile(
        rf"^ninfer-rtx{gpu}-native-v[0-9]+\.[0-9]+\.[0-9]+-beta\.[1-9][0-9]*"
        rf"-windows-x86_64-cuda13\.3-rtx{gpu}\.tar\.gz$")
    for component, gpu in (("rtx3090-windows-native", "3090"),
                           ("rtx4090-windows-native", "4090"))
}


def runtime_variant_patterns(release: str, component: str) -> tuple[re.Pattern[str], re.Pattern[str]]:
    """Published historical lineages stay frozen; new releases bind generic component shapes."""
    version = re.match(r"^v([0-9]+)\.([0-9]+)\.([0-9]+)(?:$|-)", release)
    if version is not None and tuple(map(int, version.groups())) >= (0, 20, 0):
        return RUNTIME_COMPONENT_TAG_RES[component], RUNTIME_VARIANT_PACKAGE_SHAPES[component]
    return (HISTORICAL_RUNTIME_VARIANT_RELEASE_TAG_RES[component],
            HISTORICAL_RUNTIME_VARIANT_PACKAGE_NAME_RES[component])


STATUSES = {"qualified", "preview", "blocked", "unsupported"}
TRANSPORTS = {"ssh-loopback", "local-loopback"}
COMMANDS = {
    "doctor",
    "plan",
    "install",
    "status",
    "benchmark",
    "checkpoint",
    "rollback",
    "support-bundle",
}
# OMP consumes this authority with a closed appliance capability vocabulary.
CLIENT_CAPABILITIES = (
    "tools",
    "reasoning",
    "thinking-history",
    "stateful-responses",
    "vision",
    "durable-checkpoint",
)
# What every qualified client profile must still advertise, in any release's vocabulary: the
# typed tool/result turn, reasoning, and stateful continuation. `thinking-history` and `vision`
# stay optional because a lane may qualify without them, and the continuation capability a
# release's client requires is release-specific, so the ready verifier binds that one against
# the acceptance receipt that observed it.
REQUIRED_CLIENT_CAPABILITIES = frozenset({"tools", "reasoning", "stateful-responses"})
UPSTREAM_OMP_REPOSITORY = "https://github.com/can1357/oh-my-pi"
UPSTREAM_OMP_TAG_RE = re.compile(
    r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
OMP_PROFILE_PLATFORMS = {
    "darwin-remote-ssh": "darwin-arm64",
    "windows-docker-local": "windows-x64",
    "linux-docker-local": "linux-x64",
}
OMP_FORK_FIELDS = frozenset({
    "component_repository", "component_release_tag", "component_release_id",
    "source_repository", "source_commit", "qualification_commit", "main_commit",
    "source_tree", "release_tag", "archive_bytes", "archive_sha256",
    "qualification_receipt_url", "qualification_receipt_sha256",
})


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate_upstream_omp_identity(value: dict[str, Any], label: str) -> None:
    """Shared provenance of a stock binary, whether a manifest or a client row."""
    require(value.get("distribution_kind") == "upstream-release",
            f"{label}.distribution_kind must be upstream-release")
    for key in sorted(OMP_FORK_FIELDS.intersection(value)):
        require(False, f"{label}.{key} is a fork-only field forbidden for upstream-release")
    require(value.get("upstream_repository") == UPSTREAM_OMP_REPOSITORY,
            f"{label}.upstream_repository must be {UPSTREAM_OMP_REPOSITORY}")
    tag = value.get("upstream_tag")
    require(isinstance(tag, str) and UPSTREAM_OMP_TAG_RE.fullmatch(tag) is not None,
            f"{label}.upstream_tag must be a v-prefixed semantic version")
    commit = value.get("upstream_commit")
    require(isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit) is not None,
            f"{label}.upstream_commit must be a lower-case 40-character Git commit")


def upstream_omp_asset_name(platform: str) -> str:
    return f"omp-{platform}" + (".exe" if platform.startswith("windows-") else "")


def validate_client_distribution(client: dict[str, Any], label: str, platform: str) -> None:
    # No discriminator is the historical fork contract; do not tighten old authorities.
    if "distribution_kind" not in client:
        return
    validate_upstream_omp_identity(client, label)
    require(isinstance(client.get("os"), str) and bool(client["os"].strip()),
            f"{label}.os must be non-empty")
    require(client.get("architecture") == platform.rsplit("-", 1)[1],
            f"{label}.architecture must match {platform}")
    require(client.get("asset_name") == upstream_omp_asset_name(platform),
            f"{label}.asset_name must match {platform}'s upstream binary")
    for key in ("release_id", "asset_id", "asset_bytes"):
        require(type(client.get(key)) is int and client[key] > 0,
                f"{label}.{key} must be a positive integer")
    require(client.get("published") is True, f"{label}.published must be true")
    for key in ("asset_sha256", "binary_sha256"):
        require(isinstance(client.get(key), str)
                and re.fullmatch(r"[0-9a-f]{64}", client[key]) is not None,
                f"{label}.{key} must be a lower-case SHA-256")
    require(client.get("binary_sha256") == client.get("asset_sha256"),
            f"{label}.binary_sha256 must equal asset_sha256 for an upstream raw binary")
    require(client.get("asset_url") == (
        f"{UPSTREAM_OMP_REPOSITORY}/releases/download/"
        f"{client['upstream_tag']}/{client['asset_name']}"
    ), f"{label}.asset_url must bind the upstream tag and asset name")


def load_authority(path: Path, *, allow_prepared: bool = False) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(value, dict), "compatibility authority must be an object")
    require(value.get("schema_version") == 1, "unsupported compatibility schema")
    if value.get("artifact_type") == "omp_ninfer_prepared_compatibility":
        require(allow_prepared, "prepared compatibility is not an installable authority")
        require(value.get("status") == "preparation-only", "prepared authority cannot claim readiness")
        require(isinstance(value.get("runtime_contracts"), list)
                and bool(value["runtime_contracts"]), "prepared runtime contracts are absent")
        return value
    require(isinstance(value.get("authority_id"), str) and value["authority_id"],
            "compatibility authority_id is absent")
    product_release = value.get("product_release")
    require(isinstance(product_release, str)
            and re.fullmatch(r"v\d+\.\d+\.\d+(?:-beta\.\d+)?", product_release) is not None,
            "compatibility product_release is invalid")
    require(isinstance(value.get("composition"), dict), "composition is absent")
    composition = value["composition"]
    lifecycle_source_commit = composition.get("ninfer_lifecycle_source_commit")
    require(isinstance(lifecycle_source_commit, str)
            and re.fullmatch(r"[0-9a-f]{40}", lifecycle_source_commit) is not None,
            "NInfer lifecycle source commit is invalid")
    profiles = value.get("profiles")
    require(isinstance(profiles, list), "profiles must be an array")
    require([profile.get("id") for profile in profiles] == list(PROFILE_IDS),
            "profiles must contain the closed adapter set in canonical order")
    for profile in profiles:
        profile_id = profile["id"]
        require(profile.get("adapter") == profile_id, f"{profile_id} adapter drift")
        require(profile.get("status") in STATUSES, f"{profile_id} status is invalid")
        require(profile.get("transport") in TRANSPORTS, f"{profile_id} transport is invalid")
        require(profile.get("silent_cloud_fallback") is False,
                f"{profile_id} must disable silent cloud fallback")
        commands = profile.get("commands")
        require(isinstance(commands, list) and len(commands) > 0 and len(commands) == len(set(commands)),
                f"{profile_id} commands are absent or duplicated")
        require(set(commands) <= COMMANDS, f"{profile_id} contains an unknown command")
        require(isinstance(profile.get("client_distribution"), dict),
                f"{profile_id} client distribution is absent")
        validate_client_distribution(profile["client_distribution"],
                                     f"{profile_id} client_distribution",
                                     OMP_PROFILE_PLATFORMS[profile_id])
        require(isinstance(profile.get("runtime"), dict), f"{profile_id} runtime is absent")
        capabilities = profile["runtime"].get("capabilities")
        require(isinstance(capabilities, list) and all(
            capability in CLIENT_CAPABILITIES for capability in capabilities
        ), f"{profile_id} runtime contains an unknown client capability")
        require(len(set(capabilities)) == len(capabilities),
                f"{profile_id} runtime capabilities are duplicated")
        lifecycle = profile.get("lifecycle")
        require(isinstance(lifecycle, dict), f"{profile_id} lifecycle is absent")
        require(
            lifecycle.get("script_url") == (
                "https://raw.githubusercontent.com/alphastorm/ninfer/"
                f"{lifecycle_source_commit}/tools/lifecycle/ninfer_container.py"
            ),
            f"{profile_id} lifecycle script does not bind the declared source commit",
        )
        require(isinstance(lifecycle.get("script_sha256"), str)
                and re.fullmatch(r"[0-9a-f]{64}", lifecycle["script_sha256"]) is not None,
                f"{profile_id} lifecycle script SHA-256 is invalid")
        require(isinstance(profile.get("gpu_qualification"), dict),
                f"{profile_id} GPU qualification is absent")
        gpu_status = profile["gpu_qualification"].get("status")
        require(gpu_status in {"qualified", "in qualification"},
                f"{profile_id} GPU qualification status is invalid")
        gpu_receipt = profile["gpu_qualification"].get("receipt")
        if gpu_status == "in qualification":
            require(gpu_receipt is None,
                    f"{profile_id} in-qualification GPU receipt must be pending")
        else:
            require(isinstance(gpu_receipt, dict),
                    f"{profile_id} GPU qualification receipt is absent")
            require(
                isinstance(gpu_receipt.get("url"), str)
                and re.fullmatch(
                    r"https://raw\.githubusercontent\.com/alphastorm/omp-ninfer/"
                    r"[0-9a-f]{40}/releases/"
                    + re.escape(product_release)
                    + r"/qualification/rtx5090\.json",
                    gpu_receipt["url"],
                )
                is not None,
                f"{profile_id} GPU qualification receipt URL is not immutable",
            )
            require(isinstance(gpu_receipt.get("sha256"), str)
                    and re.fullmatch(r"[0-9a-f]{64}", gpu_receipt["sha256"]) is not None,
                    f"{profile_id} GPU qualification receipt SHA-256 is invalid")
        acceptance = profile.get("acceptance_receipt")
        if acceptance is not None:
            require(isinstance(acceptance, dict), f"{profile_id} acceptance receipt is invalid")
            require(
                isinstance(acceptance.get("url"), str)
                and re.fullmatch(
                    r"https://raw\.githubusercontent\.com/alphastorm/omp-ninfer/"
                    r"[0-9a-f]{40}/releases/"
                    + re.escape(product_release)
                    + r"/acceptance/[a-z0-9-]+(?:\.[a-z0-9-]+)*\.json",
                    acceptance["url"],
                )
                is not None,
                f"{profile_id} acceptance receipt URL is not immutable",
            )
            require(
                isinstance(acceptance.get("sha256"), str)
                and re.fullmatch(r"[0-9a-f]{64}", acceptance["sha256"]) is not None,
                f"{profile_id} acceptance receipt SHA-256 is invalid",
            )
        if profile["status"] == "qualified":
            require(profile.get("acceptance_receipt") is not None,
                    f"{profile_id} qualified without acceptance")
            missing = sorted(REQUIRED_CLIENT_CAPABILITIES.difference(capabilities))
            require(not missing,
                    f"{profile_id} qualified without required capabilities {missing}")
    variants = value.get("runtime_variants", [])
    require(isinstance(variants, list), "runtime_variants must be an array")
    variant_ids = [variant.get("id") for variant in variants if isinstance(variant, dict)]
    require(len(variant_ids) == len(variants), "runtime variant must be an object")
    require(variant_ids == [item for item in RUNTIME_VARIANT_IDS if item in variant_ids],
            "runtime variants must use the closed set in canonical order")
    require(len(variant_ids) == len(set(variant_ids)), "runtime variants are duplicated")
    for variant in variants:
        variant_id = variant["id"]
        if any(key in variant for key in ("model_url", "model_bytes", "model_sha256")):
            model_url = variant.get("model_url")
            require(isinstance(model_url, str) and urlparse(model_url).scheme == "https"
                    and bool(urlparse(model_url).netloc), f"{variant_id} model URL is invalid")
            require(type(variant.get("model_bytes")) is int and variant["model_bytes"] > 0,
                    f"{variant_id} model bytes must be a positive integer")
            require(isinstance(variant.get("model_sha256"), str)
                    and re.fullmatch(r"[0-9a-f]{64}", variant["model_sha256"]) is not None,
                    f"{variant_id} model SHA-256 is invalid")
        require(variant.get("status") in STATUSES, f"{variant_id} status is invalid")
        require(variant.get("silent_cloud_fallback") is False,
                f"{variant_id} must disable silent cloud fallback")
        require(isinstance(variant.get("platform"), str) and variant["platform"],
                f"{variant_id} platform is absent")
        require(isinstance(variant.get("gpu"), str) and variant["gpu"],
                f"{variant_id} GPU is absent")
        require(isinstance(variant.get("cuda_architecture"), str)
                and re.fullmatch(r"sm_\d+[a-z]?", variant["cuda_architecture"]) is not None,
                f"{variant_id} CUDA architecture is invalid")
        require(isinstance(variant.get("maximum_context_tokens"), int)
                and variant["maximum_context_tokens"] > 0,
                f"{variant_id} context ceiling is invalid")
        require(isinstance(variant.get("installation_mode"), str)
                and variant["installation_mode"],
                f"{variant_id} installation mode is absent")
        receipt = variant.get("qualification_receipt")
        require(isinstance(receipt, dict), f"{variant_id} qualification receipt is absent")
        receipt_url = receipt.get("url")
        receipt_path = receipt.get("path")
        immutable_receipt_url = (
            isinstance(receipt_url, str)
            and re.fullmatch(
                r"https://raw\.githubusercontent\.com/alphastorm/omp-ninfer/"
                r"[0-9a-f]{40}/releases/"
                + re.escape(product_release)
                + r"/qualification/[a-z0-9-]+(?:\.[a-z0-9-]+)*\.json",
                receipt_url,
            ) is not None
        )
        local_measurement = (
            receipt_url is None
            and isinstance(receipt_path, str)
            and re.fullmatch(r"docs/measurements/[a-z0-9-]+\.json", receipt_path) is not None
        )
        require(immutable_receipt_url or local_measurement,
                f"{variant_id} qualification receipt binding is invalid")
        require(isinstance(receipt.get("sha256"), str)
                and re.fullmatch(r"[0-9a-f]{64}", receipt["sha256"]) is not None,
                f"{variant_id} qualification receipt SHA-256 is invalid")
        if "release_tag" in variant:
            release_tag = variant.get("release_tag")
            tag_pattern, package_pattern = runtime_variant_patterns(product_release, variant_id)
            require(isinstance(release_tag, str)
                    and tag_pattern.fullmatch(release_tag) is not None,
                    f"{variant_id} component release tag is invalid")
            package_name = variant.get("package_name")
            require(isinstance(package_name, str)
                    and package_pattern.fullmatch(package_name) is not None,
                    f"{variant_id} package name is invalid")
            require(isinstance(variant.get("source_commit"), str)
                    and re.fullmatch(r"[0-9a-f]{40}", variant["source_commit"]) is not None,
                    f"{variant_id} source commit is invalid")
            require(isinstance(variant.get("package_sha256"), str)
                    and re.fullmatch(r"[0-9a-f]{64}", variant["package_sha256"]) is not None,
                    f"{variant_id} package SHA-256 is invalid")
            require(isinstance(variant.get("package_bytes"), int)
                    and variant["package_bytes"] > 0,
                    f"{variant_id} package size is invalid")
            package_url = variant.get("package_url")
            if package_url is not None:
                require(
                    package_url == (
                        "https://github.com/alphastorm/ninfer/releases/download/"
                        f"{variant['release_tag']}/{variant['package_name']}"
                    ),
                    f"{variant_id} package URL does not bind its component release",
                )
        if variant["status"] == "qualified":
            require(variant.get("installable") is True,
                    f"{variant_id} qualified without an installable artifact")
    return value


def render_runtime_contracts(authority: dict[str, Any]) -> list[str]:
    contracts = authority.get("runtime_contracts", [])
    if not contracts:
        return []
    lines = ["", "## Runtime protocol boundaries", "",
             "A candidate implementation is not a qualification claim; "
             "JSON-schema support flips only after its live acceptance gate passes.", "",
             "| Lane | JSON-schema structured output | Tool-name limit | Status schema | Request-log schema |",
             "| --- | --- | ---: | ---: | ---: |"]
    for contract in contracts:
        lines.append(f"| {contract['lane']} | {contract['json_schema']} | "
                     f"{contract['tool_name_max_characters']} | {contract['status_schema_version']} | "
                     f"{contract['request_log_schema_version']} |")
    return lines


def render(authority: dict[str, Any]) -> str:
    if authority.get("artifact_type") == "omp_ninfer_prepared_compatibility":
        return "\n".join([
            "<!-- Generated by scripts/render_compatibility.py; do not edit. -->",
            f"# Compatibility preparation — {authority['product_release']}", "",
            "**Preparation only: no installable manifest or accepted candidate exists here.**",
            "The published root authority remains unchanged until the lane pin.",
            *render_runtime_contracts(authority), "",
        ])
    composition = authority["composition"]
    lines = [
        "<!-- Generated by scripts/render_compatibility.py from compatibility.json; do not edit. -->",
        "# Compatibility matrix",
        "",
        f"Authority: `{authority['authority_id']}`",
        f"Product release: `{authority['product_release']}`",
        f"Composition: **{composition['status']}**",
        "",
        "Client status is independent from each GPU runtime qualification. "
        "`preview` is not a support claim.",
        "",
        "| Profile | Client | Runtime | Transport | Adapter | Status | Installable | Acceptance |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for profile in authority["profiles"]:
        client = profile["client_distribution"]
        client_text = f"{client['os']} {client['architecture']}"
        if client.get("distribution_kind") == "upstream-release":
            client_text += (
                f" — upstream `{client['upstream_tag']}` "
                f"[`{client['asset_name']}`]({client['asset_url']}) "
                f"(sha256 `{client['asset_sha256'][:12]}`)"
            )
        gpu = profile["gpu_qualification"]
        runtime_text = f"`{gpu['profile']}`"
        if gpu.get("status") != "qualified":
            runtime_text += f" ({gpu['status']})"
        acceptance = profile.get("acceptance_receipt")
        acceptance_text = (
            f"[receipt]({acceptance['url']})" if acceptance else "pending"
        )
        lines.append(
            "| `{id}` | {client} | {gpu} | `{transport}` | `{adapter}` | "
            "**{status}** | {installable} | {acceptance} |".format(
                id=profile["id"],
                client=client_text,
                gpu=runtime_text,
                transport=profile["transport"],
                adapter=profile["adapter"],
                status=profile["status"],
                installable="yes" if profile["installable"] else "no",
                acceptance=acceptance_text,
            )
        )
    variants = authority.get("runtime_variants", [])
    if variants:
        lines.extend([
            "",
            "## Native runtime variants",
            "",
            "These variants use the same OMP clients but own separate native runtime packages and qualification receipts.",
            "",
            "| Variant | Platform | GPU | CUDA | Context | Status | Installable | Installation | Qualification |",
            "| --- | --- | --- | --- | ---: | --- | --- | --- | --- |",
        ])
        for variant in variants:
            receipt = variant["qualification_receipt"]
            receipt_text = (
                f"[receipt]({receipt['url']})"
                if receipt.get("url")
                else f"`{receipt['path']}`"
            )
            lines.append(
                "| {id} | {platform} | {gpu} | {cuda} | {context:,} | "
                "**{status}** | {installable} | {installation} | {receipt} |".format(
                    id=variant["id"],
                    platform=variant["platform"],
                    gpu=variant["gpu"],
                    cuda=variant["cuda_architecture"],
                    context=variant["maximum_context_tokens"],
                    status=variant["status"],
                    installable="yes" if variant["installable"] else "no",
                    installation=variant["installation_mode"],
                    receipt=receipt_text,
                )
            )
        if all("package_name" in variant for variant in variants):
            lines.extend(["", "Package bindings:", ""])
            for variant in variants:
                package = (
                    f"[`{variant['package_name']}`]({variant['package_url']})"
                    if variant.get("package_url")
                    else f"`{variant['package_name']}` (public URL pending)"
                )
                lines.append(
                    f"- `{variant['id']}`: component `{variant['release_tag']}`; "
                    f"package {package}; SHA-256 `{variant['package_sha256']}`; "
                    f"{variant['package_bytes']:,} bytes."
                )
        for variant in variants:
            if "model_sha256" in variant:
                lines.append(
                    f"- `{variant['id']}` model: [artifact]({variant['model_url']}); "
                    f"SHA-256 `{variant['model_sha256']}`; {variant['model_bytes']:,} bytes."
                )
    lines.extend(render_runtime_contracts(authority))
    lines.extend(["", "## Profile boundaries", ""])
    for profile in authority["profiles"]:
        lines.extend(
            [
                f"### `{profile['id']}`",
                "",
                "Commands: " + ", ".join(f"`{command}`" for command in profile["commands"]),
                "",
                "Limitations:",
                *[f"- {item}" for item in profile["limitations"]],
                "",
                "Blockers:",
                *[f"- {item}" for item in profile["blockers"]],
                "",
            ]
        )
    lines.extend(["## Composition blockers", ""])
    lines.extend(f"- {item}" for item in composition["blockers"])
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser()
    parser.add_argument("--authority", type=Path, default=root / "compatibility.json")
    parser.add_argument("--output", type=Path, default=root / "docs" / "COMPATIBILITY.md")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    rendered = render(load_authority(args.authority, allow_prepared=True))
    if args.check:
        require(args.output.read_text(encoding="utf-8") == rendered,
                "generated compatibility matrix is stale")
        print(f"verified {args.output}")
        return 0
    atomic_write(args.output, rendered)
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
