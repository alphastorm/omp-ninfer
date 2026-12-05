"""The shared identity projection for staged and promoted client profiles."""

from __future__ import annotations

import json

PROFILE_ARGUMENTS = (("--binary-sha256", ("components", "ninfer", "server_binary_sha256")),
                     ("--artifact-sha256", ("components", "model", "artifact_sha256")),
                     ("--config-sha256", ("runtime_identity", "configuration_sha256")),
                     ("--deployment-profile", ("runtime_identity", "deployment_profile")))
CLIENT_ARCHIVE_KEYS = ("component_release_tag", "asset_url", "asset_sha256", "binary_sha256")
LANE_TEMPLATE = "rtx5090-profile.json"
FAMILY_ARTIFACTS = {"qwen38": "qwen3_8_27b.ninfer", "qwen4": "qwen4_35b_a3b.ninfer"}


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
