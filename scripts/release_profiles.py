"""The shared identity projection for staged and promoted client profiles."""

from __future__ import annotations

import json
import re

PROFILE_ARGUMENTS = (("--binary-sha256", ("components", "ninfer", "server_binary_sha256")),
                     ("--artifact-sha256", ("components", "model", "artifact_sha256")),
                     ("--config-sha256", ("runtime_identity", "configuration_sha256")),
                     ("--deployment-profile", ("runtime_identity", "deployment_profile")))
CLIENT_ARCHIVE_KEYS = ("component_release_tag", "asset_url", "asset_sha256", "binary_sha256")
LANE_TEMPLATE = "rtx5090-profile.json"
FAMILY_ARTIFACTS = {"qwen38": "qwen3_8_27b.ninfer", "qwen4": "qwen4_35b_a3b.ninfer"}

# Qwen4-35B-A3B, 10 QSA layers. A page holds 64 tokens; these are stored history
# bytes, not weights or the complete allocation. Source and arithmetic are in
# examples/qwen4-long-context/README.md. Reserve additional State/allocator space.
QWEN4_BASE_CONTEXT = 131072
QWEN4_MAX_CONTEXT = 1048576
QWEN4_LONG_CONTEXT_LOG_SCHEMA = 35
QWEN4_KV_BYTES_PER_TOKEN = {"fp8": 10960, "k8v4": 8680, "nvfp4": 6400}
QWEN4_STATE_RESERVE_BYTES = 128 * 1024**2
QWEN4_POOL_RESERVE_BYTES = 1024**3


def uses_qwen4_long_context(runtime: dict) -> bool:
    window = runtime.get("maximum_context_tokens")
    return runtime.get("public_model_id") == "q4-ninfer" and type(window) is int and window > QWEN4_BASE_CONTEXT


def context_budget(lane: dict) -> dict:
    """Conservative sizing check for an explicit long-context candidate, not GPU evidence."""
    args = lane["arguments"]
    def value(flag):
        try:
            result = args[args.index(flag) + 1]
        except (ValueError, IndexError) as error:
            raise ValueError(f"long-context candidate requires a value for {flag}") from error
        if not isinstance(result, str) or result.startswith("--"):
            raise ValueError(f"long-context candidate requires a value for {flag}")
        return result
    def size(flag):
        match = re.fullmatch(r"([1-9][0-9]*)(B|KiB|MiB|GiB)", value(flag))
        if not match:
            raise ValueError(f"long-context candidate requires an explicit integer byte size for {flag}")
        return int(match[1]) * {"B": 1, "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3}[match[2]]
    window, concurrency = int(value("--max-context")), int(value("--max-concurrency"))
    policy = lane.get("context_policy")
    if not isinstance(policy, dict) or set(policy) != {"full_context_requests", "retained_full_contexts"}:
        raise ValueError("long-context candidate requires full-context and retained-session counts")
    active, retained = policy["full_context_requests"], policy["retained_full_contexts"]
    if type(active) is not int or type(retained) is not int or not 1 <= active == concurrency <= retained:
        raise ValueError("full-context count must equal scheduler concurrency, with at least as many retained sessions")
    if not 1 <= window <= QWEN4_MAX_CONTEXT:
        raise ValueError("Qwen4 context exceeds the pinned artifact's 1,048,576-token domain")
    dtype = value("--kv-dtype")
    if dtype not in QWEN4_KV_BYTES_PER_TOKEN or value("--linear-state-dtype") != "fp32":
        raise ValueError("long-context sizing requires a supported KV geometry and FP32 linear state")
    tokens = ((window + 63) // 64) * 64
    kv = tokens * QWEN4_KV_BYTES_PER_TOKEN[dtype]
    per_session = kv + QWEN4_STATE_RESERVE_BYTES
    device, host = size("--context-capacity"), size("--host-cache-capacity")
    device_required = active * per_session + QWEN4_POOL_RESERVE_BYTES
    host_required = retained * per_session + QWEN4_POOL_RESERVE_BYTES
    if device < device_required:
        raise ValueError("shared Device context pool cannot hold the declared full-context requests and reserve")
    if host < host_required:
        raise ValueError("Host context pool cannot hold the declared retained full contexts and reserve")
    # Keep the original candidate's 24 GiB non-cache container envelope, including
    # Host PLE and its admission reserve. This is a budget, not a new measured peak.
    if lane["container_memory_mib"] * 1024**2 < host + 24 * 1024**3:
        raise ValueError("container memory must include Host context plus the 24 GiB non-cache envelope")
    return {"maximum_context_tokens": window, "kv_bytes_per_session": kv,
            "device_context_bytes": device, "device_required_bytes": device_required,
            "host_context_bytes": host, "host_required_bytes": host_required,
            "full_context_requests": active, "retained_full_contexts": retained}


def client_admission_config(text: str, lane: dict) -> str:
    """Keep the shared fail-closed config's two container aliases at the selected cap."""
    concurrency = lane_runtime(lane)["maximum_concurrency"]
    for provider in ("ninfer-beta", "ninfer-main"):
        text, count = re.subn(rf"(?m)^(    {provider}: )[1-9][0-9]*$",
                             lambda match: match[1] + str(concurrency), text)
        if count != 1:
            raise ValueError(f"fail-closed config must contain exactly one {provider} admission limit")
    return text


def lane_runtime(lane: dict) -> dict:
    args = lane["arguments"]
    def value(flag):
        return args[args.index(flag) + 1]
    return {"public_model_id": lane["public_model_id"], "maximum_context_tokens": int(value("--max-context")),
            "maximum_concurrency": int(value("--max-concurrency")), "kv_dtype": value("--kv-dtype"),
            "speculative_backend": value("--spec"), "draft_tokens": int(value("--draft-tokens")),
            "vision": "--vision" in args, "preserve_thinking": "--preserve-thinking" in args,
            "require_origin_auth": "--session-checkpoint-require-origin-auth" in args}


def apply_lane_template(profile: dict, lane: dict, deployment: str) -> None:
    """Project the shared RTX 5090 launch shape onto one release-local client route."""
    model_id, args = lane["public_model_id"], lane["arguments"]
    server = profile["server"]
    profile["model"]["public_id"] = model_id
    profile["runtime_host"].update({key: lane[key] for key in
                                    ("minimum_runtime_memory_mib", "container_memory_mib", "minimum_disk_gib")})
    profile["runtime_host"]["minimum_free_memory_mib"] = lane["container_memory_mib"]
    profile["omp_provider"].update(
        model_id=model_id, request_model_id=model_id, thinking_efforts=lane["thinking_efforts"],
        effort_map=lane["effort_map"], maximum_output_tokens=lane["maximum_output_tokens"],
        context_window=int(args[args.index("--max-context") + 1]))
    # Keep route/identity arguments separate from tuning. stamp_profile binds the three hashes
    # to this cut, not an inherited asset; they do not participate in the configuration hash.
    old = server["arguments"]
    server.update(deployment_profile=deployment, status_schema_version=lane["status_schema_version"],
                  arguments=["--host", "0.0.0.0", "--port", str(server["container_port"]),
                             "--model-id", model_id, "--deployment-profile", deployment,
                             *(s for flag, _ in PROFILE_ARGUMENTS[:-1]
                               for s in (flag, old[old.index(flag) + 1])),
                             "--session-checkpoint-dir", server["checkpoint_mount_target"], *args])


def stamp_profile(profile: dict, release: str, manifest: dict, clients: dict) -> None:
    """Use the same identity projection for staged snapshots and their promoted copies."""
    profile["release"] = release
    model = manifest["components"]["model"]
    profile["model"].update(artifact_sha256=model["artifact_sha256"],
                            artifact_bytes=model["artifact_bytes"])
    profile["server"]["deployment_profile"] = manifest["runtime_identity"]["deployment_profile"]
    arguments = profile["server"]["arguments"]
    for flag, keys in PROFILE_ARGUMENTS:
        value = manifest
        for key in keys:
            value = value[key]
        arguments[arguments.index(flag) + 1] = value
    omp = manifest["components"]["omp"]
    client = profile.get("client", {})
    if omp.get("distribution_kind") == "upstream-release":
        compatibility_id = {"manual-ssh-tunnel": "darwin-remote-ssh",
                            "native-windows-docker-local": "windows-docker-local"}[
                                profile["installation_mode"]]
        profile["client"] = dict(clients[compatibility_id])
        if profile.get("status") == "candidate":
            profile.pop("status")
    elif any(key in client for key in CLIENT_ARCHIVE_KEYS):
        client["component_release_tag"] = omp["component_release_tag"]
        client["asset_url"] = omp["artifact_url"]
        client["asset_sha256"] = omp["artifact_sha256"]
        client["binary_sha256"] = omp["binary_sha256"]


def models_fragment(profile: dict, lane: dict) -> str:
    """OMP 19.4.4 accepts named efforts, not `off`; map its minimum to the server's off alias."""
    provider = profile["omp_provider"]
    key = ("'!cat \"$HOME/.omp/agent/ninfer-beta.key\"'" if profile["installation_mode"] == "manual-ssh-tunnel"
           else "NINFER_BETA_API_KEY")
    return f"""providers:
  {provider['id']}:
    baseUrl: {provider['base_url']}
    api: {provider['api']}
    apiKey: {key}
    authHeader: true
    models:
      - id: {provider['request_model_id']}
        name: {json.dumps(lane['display_name'])}
        api: {provider['api']}
        reasoning: true
        thinking:
          mode: effort
          efforts: [{', '.join(provider['thinking_efforts'])}]
          effortMap: {json.dumps(provider['effort_map'])}
        input:
          - text
          - image
        supportsTools: true
        cost: {json.dumps(provider['cost'])}
        contextWindow: {provider['context_window']}
        maxTokens: {provider['maximum_output_tokens']}
        compat:
          includeEncryptedReasoning: false
          supportsReasoningSummary: false
          statefulResponses: true
"""
