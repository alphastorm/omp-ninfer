#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
MANIFEST="$ROOT/releases/v0.21.0/manifest.json"
PROFILE="$ROOT/profiles/qwen38-rtx5090-manual-tunnel.json"
CONTAINER=omp-ninfer-beta
MODEL_PATH=
API_KEY_FILE=
LOG_DIR=
CHECKPOINT_DIR=
CHECK_CONTRACT=false
PIN_POLICY=error

usage() {
  cat <<'EOF'
usage: start-ninfer.sh --model PATH --api-key-file PATH --log-dir PATH --checkpoint-dir PATH [--production]
       start-ninfer.sh --check-contract

Starts the exact digest-pinned NInfer image of the current release on the runtime host's
loopback with a durable session store. The release manifest must be installable (`candidate`
or `ready`); a draft is rejected before Docker runs.

Pins are strict by default, including after Docker restarts. --production is for ready
releases only: it lets NInfer serve adaptively if the engine refuses the requested pin.

The profile's Host KV pool holds two sessions at the 131,072-token ceiling, so it declares the
runtime-host memory that pool needs; the launcher refuses before the load if the host is smaller.
EOF
}

while (($#)); do
  case "$1" in
    --model)
      MODEL_PATH=${2:?--model requires a path}
      shift 2
      ;;
    --api-key-file)
      API_KEY_FILE=${2:?--api-key-file requires a path}
      shift 2
      ;;
    --checkpoint-dir)
      CHECKPOINT_DIR=${2:?--checkpoint-dir requires a path}
      shift 2
      ;;
    --log-dir)
      LOG_DIR=${2:?--log-dir requires a path}
      shift 2
      ;;
    --check-contract)
      CHECK_CONTRACT=true
      shift
      ;;
    --production)
      PIN_POLICY=adaptive
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf 'error: unknown argument: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if "$CHECK_CONTRACT"; then
  if [[ "$PIN_POLICY" != error ]]; then
    printf 'error: --check-contract is always strict\n' >&2
    exit 2
  fi
  python3 "$ROOT/scripts/verify_release.py"
  printf 'launcher contract valid\n'
  exit 0
fi

if [[ -z "$MODEL_PATH" || -z "$API_KEY_FILE" || -z "$LOG_DIR" || -z "$CHECKPOINT_DIR" ]]; then
  usage >&2
  exit 2
fi

if [[ "$PIN_POLICY" == adaptive ]]; then
  python3 "$ROOT/scripts/runtime_spec_cost.py" verify-production "$ROOT" "$MANIFEST"
else
  python3 "$ROOT/scripts/verify_release.py" --require-installable
fi

CHECKPOINT_HOST_DIRECTORY=$(python3 - "$PROFILE" <<'PY'
import json
import sys
from pathlib import Path

print(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["server"].get("checkpoint_host_directory", ""))
PY
)
while [[ "$CHECKPOINT_DIR" != / && "$CHECKPOINT_DIR" == */ ]]; do
  CHECKPOINT_DIR=${CHECKPOINT_DIR%/}
done
if [[ -n "$CHECKPOINT_HOST_DIRECTORY" ]]; then
  if [[ "$(basename -- "$CHECKPOINT_DIR")" != "$CHECKPOINT_HOST_DIRECTORY" || -L "$CHECKPOINT_DIR" ]]; then
    printf 'error: --checkpoint-dir must name a separate, non-symlink %s directory; retain the prior store for rollback\n' \
      "$CHECKPOINT_HOST_DIRECTORY" >&2
    exit 1
  fi
  if [[ -e "$CHECKPOINT_DIR" && ! -O "$CHECKPOINT_DIR" ]]; then
    printf 'error: --checkpoint-dir must be owned by the invoking user\n' >&2
    exit 1
  fi
fi

# The GPU is probed inside the pinned image below: the host need not carry nvidia-smi on PATH
# (a WSL2 distro reached over ssh does not), Docker reaching the device is what matters.
for command in docker python3 sha256sum; do
  if ! command -v "$command" >/dev/null 2>&1; then
    printf 'error: required command not found: %s\n' "$command" >&2
    exit 1
  fi
done

MODEL_PATH=$(realpath -- "$MODEL_PATH")
API_KEY_FILE=$(realpath -- "$API_KEY_FILE")
# Bind directories are private to the invoking user, who is also the user the server runs as
# inside the container, so request logs and checkpoint generations come out owned by the
# operator and readable by scripts/checkpoint_sync.py without root.
for directory in "$LOG_DIR" "$CHECKPOINT_DIR"; do
  mkdir -p -- "$directory"
done
REQUESTED_CHECKPOINT_DIR=$CHECKPOINT_DIR
LOG_DIR=$(realpath -- "$LOG_DIR")
CHECKPOINT_DIR=$(realpath -- "$CHECKPOINT_DIR")
if [[ -n "$CHECKPOINT_HOST_DIRECTORY" ]]; then
  REQUESTED_CHECKPOINT_PARENT=$(realpath -- "$(dirname -- "$REQUESTED_CHECKPOINT_DIR")")
  if [[ "$(basename -- "$CHECKPOINT_DIR")" != "$CHECKPOINT_HOST_DIRECTORY" ||
        "$CHECKPOINT_DIR" != "${REQUESTED_CHECKPOINT_PARENT%/}/$(basename -- "$REQUESTED_CHECKPOINT_DIR")" ]]; then
    printf 'error: --checkpoint-dir must name a separate, non-symlink %s directory; it resolves to %s; retain the prior store for rollback\n' \
      "$CHECKPOINT_HOST_DIRECTORY" "$CHECKPOINT_DIR" >&2
    exit 1
  fi
fi
if [[ "$CHECKPOINT_DIR" == "$LOG_DIR" || "$CHECKPOINT_DIR" == "$(dirname -- "$MODEL_PATH")" ]]; then
  printf 'error: --checkpoint-dir must be its own directory, not the log or model directory\n' >&2
  exit 1
fi
if [[ ! -O "$CHECKPOINT_DIR" ]]; then
  printf 'error: --checkpoint-dir must be owned by the invoking user: %s\n' "$CHECKPOINT_DIR" >&2
  exit 1
fi
for directory in "$LOG_DIR" "$CHECKPOINT_DIR"; do
  chmod 700 -- "$directory"
done

python3 - "$API_KEY_FILE" <<'PY'
import os
import stat
import sys
from pathlib import Path

path = Path(sys.argv[1])
try:
    raw = path.read_bytes()
    mode = stat.S_IMODE(path.stat().st_mode)
except OSError as error:
    raise SystemExit(f"error: cannot read API key file: {error}")
value = raw.strip()
if not value or b"\n" in value or b"\r" in value or b"\x00" in value:
    raise SystemExit("error: API key file must contain one non-empty line")
try:
    value.decode("utf-8")
except UnicodeDecodeError:
    raise SystemExit("error: API key file must contain UTF-8") from None
if mode & 0o077:
    raise SystemExit("error: API key file must not grant group or other permissions")
PY

RELEASE_VALUES=()
while IFS= read -r -d '' value; do
  RELEASE_VALUES+=("$value")
done < <(
  python3 - "$MANIFEST" <<'PY'
import json
import sys
from pathlib import Path

manifest = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
values = (
    manifest["release"],
    manifest["components"]["ninfer"]["oci_reference"],
    manifest["components"]["ninfer"]["server_binary_sha256"],
    manifest["components"]["ninfer"]["source_commit"],
    manifest["components"]["ninfer"]["upstream_commit"],
    manifest["components"]["model"]["artifact_sha256"],
    manifest["runtime_identity"]["configuration_sha256"],
    manifest["components"]["model"]["artifact_name"],
    manifest["runtime_identity"]["public_model_id"],
)
for value in values:
    if not isinstance(value, str) or not value:
        raise SystemExit("release manifest is missing a required runtime identity")
    print(value, end="\0")
PY
)
RELEASE=${RELEASE_VALUES[0]}
IMAGE=${RELEASE_VALUES[1]}
EXPECTED_BINARY_SHA256=${RELEASE_VALUES[2]}
EXPECTED_SOURCE_COMMIT=${RELEASE_VALUES[3]}
EXPECTED_UPSTREAM_COMMIT=${RELEASE_VALUES[4]}
EXPECTED_MODEL_SHA256=${RELEASE_VALUES[5]}
EXPECTED_CONFIG_SHA256=${RELEASE_VALUES[6]}
CONTAINER_MODEL=/models/${RELEASE_VALUES[7]}
EXPECTED_MODEL_ID=${RELEASE_VALUES[8]}

PROFILE_VALUES=()
while IFS= read -r -d '' value; do
  PROFILE_VALUES+=("$value")
done < <(
  python3 - "$ROOT" "$PROFILE" "$EXPECTED_CONFIG_SHA256" <<'PY'
import json
import sys
from pathlib import Path

root, profile_path, manifest_config_sha = sys.argv[1:]
sys.path.insert(0, str(Path(root) / "scripts"))
import verify_release  # noqa: E402

profile = json.loads(Path(profile_path).read_text(encoding="utf-8"))
server = profile["server"]
# The identity this launcher declares to the server is the identity of the configuration it
# is about to run, computed the way the runtime fork's lifecycle tool computes it. Refuse to
# launch under a copied identity: a stranger's status route must describe their own server.
computed = verify_release.configuration_identity(profile)
declared = verify_release.argument_value(server["arguments"], "--config-sha256")
if computed != manifest_config_sha or declared != manifest_config_sha:
    raise SystemExit(
        "error: configuration identity mismatch\n"
        f"computed from this profile's configuration: {computed}\n"
        f"declared by the profile:                     {declared}\n"
        f"recorded by the release manifest:            {manifest_config_sha}"
    )
seccomp = Path(root) / server["checkpoint_seccomp_profile"]
if verify_release.sha256_file(seccomp) != server["checkpoint_seccomp_sha256"]:
    raise SystemExit(f"error: checkpoint seccomp profile identity changed: {seccomp}")
# The served status must report the serving values this profile launches with, not constants:
# v0.9.0 moved the RTX 5090 to two requests at once, and a launcher that still expected one
# refused its own server.
flags = ("--max-concurrency", "--max-context", "--kv-dtype")
served = dict((flag, verify_release.argument_value(server["arguments"], flag)) for flag in flags)
missing = [flag for flag, value in served.items() if value is None]
if missing:
    raise SystemExit(f"error: profile declares no {', '.join(missing)}")
for value in (
    profile["profile_id"],
    server["container_network_mode"],
    server["deployment_profile"],
    server["published_bind_host"],
    str(server["published_port"]),
    str(server["container_port"]),
    server["checkpoint_mount_target"],
    str(seccomp),
    # 0 when the profile declares no runtime-host memory floor; the long-session profile does,
    # because its Host KV pool holds two sessions at the context ceiling instead of one.
    str(profile.get("runtime_host", {}).get("minimum_runtime_memory_mib", 0)),
    served["--max-concurrency"],
    served["--max-context"],
    served["--kv-dtype"],
    str(server.get("status_schema_version", 1)),
    str(profile["runtime_host"].get("container_memory_mib", 0)),
    server.get("spec_cost_table", {}).get("sha256", ""),
    *server["arguments"],
):
    print(value, end="\0")
PY
)
PROFILE_ID=${PROFILE_VALUES[0]}
CONTAINER_NETWORK_MODE=${PROFILE_VALUES[1]}
EXPECTED_DEPLOYMENT_PROFILE=${PROFILE_VALUES[2]}
PUBLISHED_BIND_HOST=${PROFILE_VALUES[3]}
PUBLISHED_PORT=${PROFILE_VALUES[4]}
CONTAINER_PORT=${PROFILE_VALUES[5]}
CHECKPOINT_MOUNT_TARGET=${PROFILE_VALUES[6]}
SECCOMP_PROFILE=${PROFILE_VALUES[7]}
MINIMUM_RUNTIME_MEMORY_MIB=${PROFILE_VALUES[8]}
EXPECTED_MAX_CONCURRENCY=${PROFILE_VALUES[9]}
EXPECTED_MAX_CONTEXT=${PROFILE_VALUES[10]}
EXPECTED_KV_CACHE=${PROFILE_VALUES[11]}
EXPECTED_STATUS_SCHEMA=${PROFILE_VALUES[12]}
CONTAINER_MEMORY_MIB=${PROFILE_VALUES[13]}
PIN_SHA=${PROFILE_VALUES[14]}
PROFILE_ARGS=("${PROFILE_VALUES[@]:15}")
if [[ -n "$PIN_SHA" ]]; then
  CONTAINER_MODEL=/models/model.ninfer
fi
MEMORY_ARGS=()
if ((CONTAINER_MEMORY_MIB > 0)); then
  MEMORY_ARGS=(--memory "${CONTAINER_MEMORY_MIB}m" --memory-swap "${CONTAINER_MEMORY_MIB}m")
fi

if [[ ! -f "$MODEL_PATH" ]]; then
  printf 'error: model is not a regular file: %s\n' "$MODEL_PATH" >&2
  exit 1
fi
ACTUAL_MODEL_SHA256=$(sha256sum -- "$MODEL_PATH" | cut -d ' ' -f 1)
if [[ "$ACTUAL_MODEL_SHA256" != "$EXPECTED_MODEL_SHA256" ]]; then
  printf 'error: model SHA-256 mismatch\nexpected: %s\nactual:   %s\n' \
    "$EXPECTED_MODEL_SHA256" "$ACTUAL_MODEL_SHA256" >&2
  exit 1
fi

if docker container inspect "$CONTAINER" >/dev/null 2>&1; then
  printf 'error: container already exists: %s\n' "$CONTAINER" >&2
  printf 'Run examples/manual-tunnel/stop-ninfer.sh first; checkpoints in %s survive it.\n' "$CHECKPOINT_DIR" >&2
  exit 1
fi

docker pull "$IMAGE"
ACTUAL_BINARY_SHA256=$(
  docker run --rm --entrypoint sha256sum "$IMAGE" /usr/local/bin/ninfer-serve |
    cut -d ' ' -f 1
)
if [[ "$ACTUAL_BINARY_SHA256" != "$EXPECTED_BINARY_SHA256" ]]; then
  printf 'error: NInfer server binary SHA-256 mismatch\nexpected: %s\nactual:   %s\n' \
    "$EXPECTED_BINARY_SHA256" "$ACTUAL_BINARY_SHA256" >&2
  exit 1
fi
if ! docker run --rm --gpus all --entrypoint nvidia-smi "$IMAGE" \
    --query-gpu=name,memory.total,compute_cap --format=csv,noheader; then
  printf 'error: Docker cannot reach an NVIDIA GPU from the pinned image\n' >&2
  exit 1
fi

# Prove Docker can actually stage this route's bind mounts before launching an 18 GB server on
# them. On Docker Desktop the mounts are staged per container, from the filesystem the paths
# live on - a WSL distro for the documented Windows route - and a distro or engine restart
# replaces that staging. A container created against replaced staging does not fail cleanly: it
# either cannot start ("not a directory" against the staging placeholder, recorded as exit 127)
# or it starts with empty files, the server rejects its own empty `--api-key`, prints usage, and
# exits 1 - which `--restart` policies turn into a loop. Both shapes cost an operator hours to
# read; an empty mount seen from inside a throwaway container is one line.
STAGING_PROBE=$(
  docker run --rm \
    --volume "$MODEL_PATH:$CONTAINER_MODEL:ro" \
    --volume "$API_KEY_FILE:/run/secrets/ninfer_api_key:ro" \
    --volume "$CHECKPOINT_DIR:$CHECKPOINT_MOUNT_TARGET" \
    --entrypoint /bin/sh "$IMAGE" -c \
    'printf "model=%s key=%s store=%s mem=%s\n" \
       "$(wc -c < "$2" 2>/dev/null | tr -d "[:space:]" || echo 0)" \
       "$(wc -c < /run/secrets/ninfer_api_key 2>/dev/null | tr -d "[:space:]" || echo 0)" \
       "$(test -d "$1" && echo directory || echo missing)" \
       "$(awk "/^MemTotal:/ {print int(\$2 / 1024)}" /proc/meminfo)"' sh "$CHECKPOINT_MOUNT_TARGET" "$CONTAINER_MODEL"
) || {
  printf 'error: Docker could not read this route'"'"'s bind mounts from a throwaway container\n' >&2
  exit 1
}
PROBE_MODEL_BYTES=${STAGING_PROBE#model=}
PROBE_MODEL_BYTES=${PROBE_MODEL_BYTES%% *}
PROBE_KEY_BYTES=${STAGING_PROBE#*key=}
PROBE_KEY_BYTES=${PROBE_KEY_BYTES%% *}
PROBE_STORE=${STAGING_PROBE##*store=}
PROBE_MEMORY_MIB=${STAGING_PROBE##*mem=}
PROBE_STORE=${PROBE_STORE%% *}
ACTUAL_MODEL_BYTES=$(wc -c < "$MODEL_PATH" | tr -d '[:space:]')
if [[ "$PROBE_MODEL_BYTES" != "$ACTUAL_MODEL_BYTES" || "$PROBE_KEY_BYTES" == 0 || "$PROBE_STORE" != directory ]]; then
  printf 'error: Docker staged this route'"'"'s bind mounts incompletely\n' >&2
  printf 'inside a throwaway container: %s\n' "$STAGING_PROBE" >&2
  printf 'on this host: model=%s key=%s store=%s\n' \
    "$ACTUAL_MODEL_BYTES" "$(wc -c < "$API_KEY_FILE" | tr -d '[:space:]')" "$CHECKPOINT_DIR" >&2
  printf 'On Docker Desktop this is the engine having lost the filesystem these paths live on:\n' >&2
  printf 'start the WSL distro that owns them, restart Docker Desktop while it is running, and retry.\n' >&2
  exit 1
fi

# A Host KV pool the runtime host cannot back does not degrade, it dies: the same 16 GiB pool
# that keeps two 131,072-token sessions resident in a 32 GiB WSL VM was OOM-killed mid-request
# in a 24 GiB one (container exit 137, `Out of memory: Killed process (ninfer-serve)` in the
# kernel log, and the kill took an unrelated process with it). The profile declares the floor it
# measured, and this refusal is what an operator gets instead of that.
if ((MINIMUM_RUNTIME_MEMORY_MIB > 0)) && ((PROBE_MEMORY_MIB < MINIMUM_RUNTIME_MEMORY_MIB)); then
  printf 'error: profile %s needs %s MiB of runtime-host memory; this host offers %s MiB\n' \
    "$PROFILE_ID" "$MINIMUM_RUNTIME_MEMORY_MIB" "$PROBE_MEMORY_MIB" >&2
  printf 'On Docker Desktop the container sees the WSL utility VM, which takes half the machine'"'"'s\n' >&2
  printf 'RAM by default. Raise it in %%UserProfile%%\\.wslconfig:\n\n  [wsl2]\n  memory=%sGB\n\n' \
    "$(( (MINIMUM_RUNTIME_MEMORY_MIB + 1023) / 1024 + 4 ))" >&2
  printf 'then `wsl --shutdown` and retry.\n' >&2
  exit 1
fi

PIN_MOUNT=()
PIN_ARGS=()
if [[ -n "$PIN_SHA" ]]; then
  PIN_VALUES=()
  while IFS= read -r -d '' value; do
    PIN_VALUES+=("$value")
  done < <(
    python3 "$ROOT/scripts/runtime_spec_cost.py" stage "$ROOT" "$MANIFEST" "$PIN_POLICY" \
      "$CHECKPOINT_DIR" "$LOG_DIR" "$MODEL_PATH" "$API_KEY_FILE"
  )
  if [[ ${#PIN_VALUES[@]} != 7 || "${PIN_VALUES[4]}" != "$PIN_SHA" ]]; then
    printf 'error: staged spec cost request does not match the verified release profile\n' >&2
    exit 1
  fi
  PIN_SOURCE=${PIN_VALUES[0]}
  PIN_MOUNT=(--mount "type=bind,source=$PIN_SOURCE,target=/run/ninfer/spec-cost,readonly")
  PIN_ARGS=("${PIN_VALUES[@]:1}")
fi

# The container binds every interface inside its own network namespace and Docker publishes
# that port on the runtime host's loopback only. This is the one shape that reaches the
# operator on Docker Desktop, where a "host" network is the engine VM's, not the machine's
# (omp-ninfer#15). The server runs as the invoking user with every capability dropped and the
# repository-owned io_uring seccomp profile the durable store's restore path needs.
CONTAINER_ID=$(
  docker run --detach \
    --name "$CONTAINER" \
    --restart no \
    ${MEMORY_ARGS[@]+"${MEMORY_ARGS[@]}"} \
    --gpus all \
    --network "$CONTAINER_NETWORK_MODE" \
    --publish "$PUBLISHED_BIND_HOST:$PUBLISHED_PORT:$CONTAINER_PORT" \
    --user "$(id -u):$(id -g)" \
    --cap-drop ALL \
    --security-opt no-new-privileges=true \
    --security-opt "seccomp=$SECCOMP_PROFILE" \
    --ipc host \
    --label "org.omp-ninfer.release=$RELEASE" \
    --label "org.omp-ninfer.profile=$PROFILE_ID" \
    --label "org.ninfer.source-commit=$EXPECTED_SOURCE_COMMIT" \
    --label "org.ninfer.config-sha256=$EXPECTED_CONFIG_SHA256" \
    --volume "$MODEL_PATH:$CONTAINER_MODEL:ro" \
    --volume "$API_KEY_FILE:/run/secrets/ninfer_api_key:ro" \
    --volume "$LOG_DIR:/logs" \
    --volume "$CHECKPOINT_DIR:$CHECKPOINT_MOUNT_TARGET" \
    ${PIN_MOUNT[@]+"${PIN_MOUNT[@]}"} \
    "$IMAGE" \
    /usr/local/bin/ninfer-serve \
    "$CONTAINER_MODEL" \
    "${PROFILE_ARGS[@]}" \
    ${PIN_ARGS[@]+"${PIN_ARGS[@]}"} \
    --api-key-file /run/secrets/ninfer_api_key \
    --request-log-jsonl /logs/requests.jsonl
)
if [[ -n "$PIN_SHA" ]]; then
  docker container inspect "$CONTAINER" | \
    python3 "$ROOT/scripts/runtime_spec_cost.py" inspect "$PIN_SOURCE" "$PIN_SHA" "$PIN_POLICY"
fi
printf 'started %s (%s)\n' "$CONTAINER" "$CONTAINER_ID"

probe_loopback() {
  python3 - "$PUBLISHED_BIND_HOST" "$PUBLISHED_PORT" <<'PY'
import socket
import sys

probe = socket.socket()
probe.settimeout(3)
try:
    probe.connect((sys.argv[1], int(sys.argv[2])))
except OSError:
    sys.exit(1)
finally:
    probe.close()
PY
}

PREFLIGHT_DEADLINE=$((SECONDS + 900))
LOOPBACK_REACHABLE=false
while ((SECONDS < PREFLIGHT_DEADLINE)); do
  if probe_loopback; then
    LOOPBACK_REACHABLE=true
    break
  fi
  if [[ "$(docker container inspect --format '{{.State.Running}}' "$CONTAINER")" != true ]]; then
    printf 'error: %s exited before it became ready; see `docker logs %s`\n' "$CONTAINER" "$CONTAINER" >&2
    exit 1
  fi
  sleep 5
done
if [[ "$LOOPBACK_REACHABLE" != true ]]; then
  printf 'error: NInfer did not become ready within 900 seconds: loopback connection never succeeded\n' >&2
  printf 'Inspect `docker logs %s`; the container is left in place for diagnosis.\n' "$CONTAINER" >&2
  exit 1
fi

python3 - \
  "$ROOT" \
  "$API_KEY_FILE" \
  "$EXPECTED_UPSTREAM_COMMIT" \
  "$EXPECTED_SOURCE_COMMIT" \
  "$EXPECTED_BINARY_SHA256" \
  "$EXPECTED_MODEL_SHA256" \
  "$EXPECTED_CONFIG_SHA256" \
  "$EXPECTED_DEPLOYMENT_PROFILE" \
  "$EXPECTED_MAX_CONCURRENCY" \
  "$EXPECTED_MAX_CONTEXT" \
  "$EXPECTED_KV_CACHE" \
  "$EXPECTED_STATUS_SCHEMA" \
  "$EXPECTED_MODEL_ID" \
  "$PIN_SHA" \
  "$PIN_POLICY" \
  "http://$PUBLISHED_BIND_HOST:$PUBLISHED_PORT/v1/ninfer/status" <<'PY'
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

(root, key_path, upstream, source, binary_sha, model_sha, config_sha, deployment_profile,
 max_concurrency, max_context, kv_cache, status_schema, model_id, pin_sha, policy, status_url) = sys.argv[1:]
sys.path.insert(0, str(Path(root) / "scripts"))
from spec_cost_pins import observe
api_key = Path(key_path).read_text(encoding="utf-8").strip()
request = urllib.request.Request(
    status_url,
    headers={"Authorization": f"Bearer {api_key}"},
)
deadline = time.monotonic() + 900
last_error = "server did not answer"
while time.monotonic() < deadline:
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            status = json.load(response)
        break
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as error:
        last_error = str(error)
        time.sleep(5)
else:
    raise SystemExit(f"error: NInfer did not become ready within 900 seconds: {last_error}")

identity = status.get("identity", {})
runtime = status.get("runtime", {})
scheduler = status.get("scheduler", {})
expected = {
    "artifact_type": (status.get("artifact_type"), "ninfer_server_status"),
    "schema_version": (status.get("schema_version"), int(status_schema)),
    "status": (status.get("status"), "ok"),
    "upstream_base_sha": (identity.get("upstream_base_sha"), upstream),
    "patch_stack_sha": (identity.get("patch_stack_sha"), source),
    "source_dirty": (identity.get("source_dirty"), False),
    "deployment_profile": (identity.get("deployment_profile"), deployment_profile),
    "binary_sha256": (identity.get("binary_sha256"), binary_sha),
    "model_artifact_sha256": (identity.get("model_artifact_sha256"), model_sha),
    "config_sha256": (identity.get("config_sha256"), config_sha),
    "public_model_id": (runtime.get("public_model_id"), model_id),
    "max_context": (runtime.get("max_context"), int(max_context)),
    "kv_cache": (runtime.get("kv_cache"), kv_cache),
    "max_concurrency": (scheduler.get("max_concurrency"), int(max_concurrency)),
}
mismatches = [
    f"{name}: expected {wanted!r}, got {actual!r}"
    for name, (actual, wanted) in expected.items()
    if actual != wanted
]
if mismatches:
    raise SystemExit("error: authenticated NInfer identity mismatch\n" + "\n".join(mismatches))
try:
    outcome = observe(status.get("speculative"), pin_sha or None, policy)
except ValueError as error:
    raise SystemExit(f"error: {error}") from None
receipt = {
    "artifact_type": status["artifact_type"],
    "schema_version": status["schema_version"],
    "status": status["status"],
    "public_model_id": runtime["public_model_id"],
    "deployment_profile": identity["deployment_profile"],
    "binary_sha256": identity["binary_sha256"],
    "model_artifact_sha256": identity["model_artifact_sha256"],
    "config_sha256": identity["config_sha256"],
}
if outcome is not None:
    receipt["spec_cost_table"] = outcome
print(json.dumps(receipt, indent=2, sort_keys=True))
PY

printf 'NInfer is ready on the runtime host loopback http://%s:%s with a durable session store at %s\n' \
  "$PUBLISHED_BIND_HOST" "$PUBLISHED_PORT" "$CHECKPOINT_DIR"
