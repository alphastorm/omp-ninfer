"""Capture a DFlash2 table on the selected RTX 5090 during a qualification window."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
from uuid import UUID, uuid4

from runtime_spec_cost import status_at, verify_serve_config
import spec_cost_pins as pins
from verify_release import argument_value, lane_template_errors, sha256_file


def docker(*args: str, timeout: int = 90) -> str:
    result = subprocess.run(["docker", *args], stdin=subprocess.DEVNULL, capture_output=True,
                            encoding="utf-8", timeout=timeout)
    if result.returncode:
        raise ValueError(f"Docker {args[0]} failed (exit {result.returncode}); inspect the local Docker host")
    return result.stdout.strip()


def hardware_digest(gpu: str) -> str:
    # Same visibility as the release/capture (--gpus all). A PCI ordinal or a SKU alone is not custody.
    name, separator, identifier = gpu.partition(",")
    identifier = identifier.strip()
    pins.require(separator and "\n" not in gpu and name.strip() in {"NVIDIA GeForce RTX 5090", "GeForce RTX 5090"}
                 and identifier.startswith("GPU-"), "capture requires exactly one visible RTX 5090")
    return pins.sha256(f"GPU-{UUID(identifier[4:])}".encode("ascii"))


def bind(source: Path, target: str, readonly: bool = False) -> str:
    pins.require(not any(char in str(source) for char in (",", "\n", "\r", '"')), "invalid Docker bind source")
    return f"type=bind,source={source},target={target}" + (",readonly" if readonly else "")


def private_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    pins.require(port not in {18088, 18089}, "capture cannot claim a production or documented route port")
    return port


def capture_command(args, lane, model, scratch, out, name, port):
    # Match the public route's memory limit (including no swap), GPU/CPU visibility, UID,
    # IPC, seccomp and tuning. Only the port, disposable bind sources and save flag differ.
    # Inherit the CUDA runtime entrypoint, just as the release launcher does.
    memory = f"{lane['container_memory_mib']}m"
    model_target = "/models/model.ninfer"
    return ("create", "--name", name, "--restart", "no", "--memory", memory, "--memory-swap", memory,
            "--gpus", "all", "--network", "bridge", "--publish", f"127.0.0.1:{port}:8080",
            "--user", f"{os.geteuid()}:{os.getegid()}", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges=true", "--security-opt", f"seccomp={args.seccomp.resolve()}",
            "--ipc", "host", "--mount", bind(model, model_target, True),
            "--mount", bind(scratch / "key", "/run/secrets/ninfer_api_key", True),
            "--mount", bind(scratch / "logs", "/logs"),
            "--mount", bind(scratch / "checkpoints", pins.CHECKPOINT_MOUNT),
            "--mount", bind(out, "/capture"), args.image, "/usr/local/bin/ninfer-serve", model_target,
            "--host", "0.0.0.0", "--port", "8080", "--model-id", lane["public_model_id"],
            "--deployment-profile", f"qwen4-5090-{args.release}", "--binary-sha256", args.binary_sha256,
            "--artifact-sha256", lane["model"]["artifact_sha256"], "--api-key-file", "/run/secrets/ninfer_api_key",
            "--request-log-jsonl", "/logs/requests.jsonl", "--session-checkpoint-dir", pins.CHECKPOINT_MOUNT,
            *lane["arguments"], "--save-spec-cost-table", f"/capture/{pins.TABLE_NAME}")


def wait_for_capture(container: str, url: str, key: str, timeout: int) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            return status_at(url, key)
        except urllib.error.HTTPError as error:
            raise ValueError(f"capture status returned HTTP {error.code}") from None
        except OSError:
            running = docker("container", "inspect", "--format", "{{.State.Running}}", container)
            pins.require(running == "true", "capture server exited before authenticated startup")
            time.sleep(1)
    raise ValueError("timed out waiting for authenticated capture startup")


def capture(args) -> dict:
    pins.require(re.fullmatch(r"v\d+\.\d+\.\d+", args.release), "capture requires a GA product version")
    pins.require(args.image.startswith(pins.REFERENCE + "sha256:")
                 and pins.is_sha(args.image.removeprefix(pins.REFERENCE + "sha256:")),
                 "capture requires the candidate image by immutable digest")
    pins.require(pins.is_sha(args.source_commit, 40) and pins.is_sha(args.binary_sha256)
                 and pins.is_sha(args.hardware_id_sha256), "capture requires source, binary and GPU custody hashes")
    lane_raw = args.lane_template.read_bytes()
    lane = pins.decode(lane_raw)
    pins.require(not (errors := lane_template_errors(lane)), "; ".join(errors))
    pins.require(sha256_file(args.seccomp) == pins.CHECKPOINT_SECCOMP_SHA256,
                 "capture must retain the release lifecycle's checkpoint seccomp")
    model = args.model.resolve(strict=True)
    artifact = lane["model"]
    pins.require(model.is_file() and model.stat().st_size == artifact["artifact_bytes"]
                 and sha256_file(model) == artifact["artifact_sha256"], "candidate model bytes differ from lane template")
    out = args.out.absolute()
    pins.require(out.parent.resolve(strict=True) == out.parent and not out.is_relative_to(model),
                 "capture output requires a new directory under a resolved scratch parent")
    out.mkdir(mode=0o700)  # Refuse a pre-existing directory or table; never recapture in place.
    docker("pull", args.image, timeout=600)
    binary = docker("run", "--rm", "--network", "none", "--entrypoint", "sha256sum", args.image,
                    "/usr/local/bin/ninfer-serve").split()
    pins.require(binary and binary[0] == args.binary_sha256, "candidate ninfer-serve binary SHA-256 differs")

    def custody():
        return hardware_digest(docker("run", "--rm", "--gpus", "all", "--network", "none",
                                      "--entrypoint", "nvidia-smi", args.image,
                                      "--query-gpu=name,uuid", "--format=csv,noheader"))

    hardware = custody()
    pins.require(hardware == args.hardware_id_sha256, "observed GPU differs from authorized hardware custody")
    with tempfile.TemporaryDirectory(prefix=".runtime-", dir=out) as temporary:
        scratch = Path(temporary)
        key = secrets.token_hex(32)
        fd = os.open(scratch / "key", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(key + "\n")
        for label in ("logs", "checkpoints"):
            (scratch / label).mkdir(mode=0o700)
        export = scratch / "export"
        export.mkdir(mode=0o700)
        port = private_port()
        container = docker(*capture_command(args, lane, model, scratch, export, f"ninfer-pin-capture-{uuid4().hex}", port))
        try:
            # The stopped container shows the entrypoint inherited from the digest-pinned image
            # and the effective Cmd Docker will start, not the image's overridden default Cmd.
            verify_serve_config(json.loads(docker("container", "inspect", "--format", "{{json .Config}}", container)))
            docker("start", container)
            published = docker("port", container, "8080/tcp")
            pins.require(published == f"127.0.0.1:{port}", "capture did not bind its disposable loopback port")
            status = wait_for_capture(container, f"http://{published}/v1/ninfer/status", key, args.timeout)
            identity, runtime = status["identity"], status["runtime"]
            pins.require(all(identity.get(field) == value for field, value in {
                "patch_stack_sha": args.source_commit, "binary_sha256": args.binary_sha256,
                "model_artifact_sha256": artifact["artifact_sha256"], "build_profile": "rtx5090",
                "deployment_profile": f"qwen4-5090-{args.release}"}.items())
                and identity.get("source_dirty") is False and runtime.get("public_model_id") == lane["public_model_id"]
                and runtime.get("speculative_backend") == "dflash2"
                and runtime.get("max_context") == int(argument_value(lane["arguments"], "--max-context"))
                and status["scheduler"].get("max_concurrency") == int(argument_value(lane["arguments"], "--max-concurrency")),
                "captured startup identity differs from the candidate and lane template")
            pins.observe(status.get("speculative"), None, capture=True)
            raw = pins.bounded_bytes(export / pins.TABLE_NAME)
            table_key = pins.table_key(raw)
            pins.require(custody() == hardware, "capture GPU custody changed")
        finally:
            docker("rm", "--force", container)
    receipt = pins.capture_subject(args.release, args.image, args.source_commit, args.binary_sha256,
                                   artifact["artifact_sha256"], lane["public_model_id"], pins.sha256(lane_raw), hardware)
    receipt.update(format=pins.FORMAT, key=table_key, table_sha256=pins.sha256(raw))
    with (out / pins.TABLE_NAME).open("xb") as stream:
        stream.write(raw)
    with (out / "capture.json").open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, indent=2)
        stream.write("\n")
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("release", "image", "source-commit", "binary-sha256", "hardware-id-sha256"):
        parser.add_argument(f"--{name}", required=True)
    for name in ("lane-template", "seccomp", "model", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()
    if not 0 < args.timeout <= 1800:
        parser.error("--timeout must be 1–1800 seconds within the authorized window")
    try:
        receipt = capture(args)
    except (ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print(f"capture refused: {error}", file=sys.stderr)
        return 1
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
