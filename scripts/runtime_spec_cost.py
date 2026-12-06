"""Stage and observe a release pin for the shared RTX 5090 host launcher."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import urllib.request

from release_io import atomic_write
import spec_cost_pins as pins


def pin_arguments(digest: str, policy: str) -> list[str]:
    return ["--spec-cost-table", f"{pins.MOUNT_TARGET}/{pins.TABLE_NAME}",
            "--spec-cost-table-sha256", digest, "--spec-cost-table-on-refusal", policy]


def status_at(endpoint: str, key: str, timeout: float = 5.0) -> dict:
    request = urllib.request.Request(endpoint, headers={"Authorization": f"Bearer {key}"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout) as response:
        status = json.load(response)
    pins.require(status.get("artifact_type") == "ninfer_server_status"
                 and status.get("schema_version") == 2 and status.get("status") == "ok",
                 "wrong authenticated NInfer status envelope")
    return status


def release_status(manifest: dict, endpoint: str, key_file: Path) -> dict | None:
    """Sample a restart of the manifest's primary container, never a native variant."""
    if "spec_cost_table" not in manifest:
        return None
    status = status_at(endpoint, key_file.read_text(encoding="utf-8").strip())
    engine, model = (manifest["components"][item] for item in ("ninfer", "model"))
    runtime = manifest["runtime_identity"]
    identity = status["identity"]
    pins.require(identity.get("source_dirty") is False
                 and status["runtime"].get("public_model_id") == runtime["public_model_id"]
                 and all(identity.get(key) == value for key, value in {
                     "patch_stack_sha": engine["source_commit"], "binary_sha256": engine["server_binary_sha256"],
                     "model_artifact_sha256": model["artifact_sha256"],
                     "config_sha256": runtime["configuration_sha256"],
                     "deployment_profile": runtime["deployment_profile"]}.items()),
                 "authenticated pinned status differs from the installed release")
    return pins.observe(status.get("speculative"), manifest["spec_cost_table"]["table"]["sha256"])


def stage_table(pin: pins.ReleasePin, base: Path, occupied: list[Path], policy: str) -> Path:
    """Keep the directory stable across Docker restarts; only the file may be unavailable."""
    directory = base / pin.digest
    pins.require(not any(char in str(directory) for char in (",", "\n", "\r", '"')),
                 "spec cost directory is not a valid Docker bind source")
    pins.require(all(not (directory.is_relative_to(path) or path.is_relative_to(directory))
                     for path in occupied), "spec cost directory must be separate from other mounts")
    for path in (base, directory):
        path.mkdir(mode=0o700, exist_ok=True)
        metadata = path.lstat()
        pins.require(path.is_dir() and not path.is_symlink() and metadata.st_uid == os.geteuid()
                     and not metadata.st_mode & 0o077, "spec cost directory must be private and owner-controlled")
    table = directory / pins.TABLE_NAME
    pins.require(all(child == table for child in directory.iterdir()) and not table.is_symlink(),
                 "spec cost mount directory must contain only the regular table")
    if pin.source.refusal is not None:
        pins.require(policy == "adaptive", f"spec cost table refused: {pin.source.refusal}")
        print(f"spec cost table preflight: {pin.source.refusal} (expected {pin.digest}); "
              "the engine will validate the requested pin", file=sys.stderr)
    if pin.source.raw is None:
        table.unlink(missing_ok=True)  # Do not silently substitute a valid table from a previous install.
    else:
        atomic_write(table, pin.source.raw)
    return directory


def staging_directory(checkpoints: Path) -> Path:
    return checkpoints.with_name(checkpoints.name + "-spec-cost")


def verify_serve_config(config: dict) -> list[str]:
    # The published runtime inherits the CUDA base entrypoint and supplies serve as Cmd.
    pins.require(config.get("Entrypoint") == ["/opt/nvidia/nvidia_entrypoint.sh"],
                 "NInfer container entrypoint differs from the CUDA runtime image")
    command = config.get("Cmd")
    pins.require(isinstance(command, list) and command and command[0] == "/usr/local/bin/ninfer-serve",
                 "NInfer server command must invoke /usr/local/bin/ninfer-serve")
    return command


def verify_mount(inspected: dict, source: Path, digest: str, policy: str) -> None:
    mounts = [mount for mount in inspected["Mounts"] if mount.get("Destination") == pins.MOUNT_TARGET]
    pins.require(len(mounts) == 1 and mounts[0]["Type"] == "bind" and mounts[0]["RW"] is False
                 and os.path.samefile(mounts[0]["Source"], source),
                 "NInfer spec cost mount differs from the dedicated read-only directory")
    command = verify_serve_config(inspected["Config"])
    options = pin_arguments(digest, policy)
    pins.require(all(command.count(flag) == 1 and command[command.index(flag) + 1] == value
                         for flag, value in zip(options[::2], options[1::2]))
                 and not any(arg.split("=", 1)[0] in pins.TABLE_FLAGS - set(options[::2])
                             or "=" in arg and arg.split("=", 1)[0] in pins.TABLE_FLAGS for arg in command),
                 "NInfer server command does not request the exact spec cost pin and policy")


def main() -> int:
    from verify_release import ContractError, load_json, validate

    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    verify = subs.add_parser("verify-production", help="run the installable gate for a production pin launch")
    stage = subs.add_parser("stage")
    inspect = subs.add_parser("inspect")
    check = subs.add_parser("check-route")
    check.add_argument("root", type=Path)
    check.add_argument("--release")
    check.add_argument("endpoint")
    check.add_argument("key", type=Path)
    for sub in (verify, stage):
        sub.add_argument("root", type=Path)
        sub.add_argument("manifest", type=Path)
    stage.add_argument("policy", choices=("error", "adaptive"))
    stage.add_argument("checkpoints", type=Path)
    stage.add_argument("logs", type=Path)
    stage.add_argument("model", type=Path)
    stage.add_argument("key", type=Path)
    inspect.add_argument("source", type=Path)
    inspect.add_argument("digest")
    inspect.add_argument("policy", choices=("error", "adaptive"))
    args = parser.parse_args()
    try:
        if args.command == "inspect":
            (container,) = json.load(sys.stdin)
            verify_mount(container, args.source, args.digest, args.policy)
            return 0
        root = args.root.resolve()
        if args.command == "check-route":
            from verify_release import resolve_product_release

            release = resolve_product_release(root, args.release)
            manifest = load_json(root / "releases" / release / "manifest.json")
            if (outcome := release_status(manifest, args.endpoint, args.key)) is not None:
                print(json.dumps(outcome, sort_keys=True))
            return 0
        manifest = load_json(args.manifest)
        if args.command == "verify-production":
            # The ordinary verifier and all candidate/qualification calls stay strict.
            _, errors = validate(root, False, True, manifest["release"], _production_pin_install=True)
            if errors:
                raise ValueError("\n".join(errors))
        else:
            pin = pins.release_pin(root, manifest, production_install=args.policy == "adaptive"
                                   and manifest["status"] == "ready")
            pins.require(pin is not None, "no release spec cost pin was requested")
            directory = stage_table(pin, staging_directory(args.checkpoints),
                                    [args.checkpoints, args.logs, args.model, args.key], args.policy)
            for value in (str(directory), *pin_arguments(pin.digest, args.policy)):
                print(value, end="\0")
    except (ContractError, OSError, ValueError, TypeError, KeyError, IndexError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
