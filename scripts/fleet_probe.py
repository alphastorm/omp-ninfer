#!/usr/bin/env python3
"""Fleet prefix-locality probe: base -> warm edit -> checkpoint -> fanout -> restart -> forks.

Measures the exact pattern the template-fork roadmap bets on, against a live lane,
as an ordinary client session (no server mutation): one large base turn (the
"template": system prompt plus repository context), a warm continuation, an
explicit checkpoint, N branches from the base response id while it is device
resident, an optional process restart, a resume, and N more branches from the same
base id after the restart — the first of which pays the lazy restore from the
checkpoint instead of a re-prefill. Every step records wall time; server-side
reuse classes are joined from the lane's request JSONL when a ``--log-cmd`` is
given (a shell command printing recent request-log lines).

The receipt is public-safe by construction: synthetic prompt content, lane labels
instead of hostnames, no key material.

Example:
  python3 scripts/fleet_probe.py --lane main-5090 \
    --base-url http://127.0.0.1:18191 --api-key-file ~/.omp/agent/ninfer-5090.key \
    --base-tokens 56000 --branches 4 \
    --restart-cmd 'ssh qwen-5090 "docker restart --time 30 ninfer-5090"' \
    --log-cmd 'ssh qwen-5090 "wsl -d Ubuntu-24.04 -e bash -c \"cat /path/to/window/requests-*.jsonl\""' \
    --receipt docs/measurements/$(date +%F)-fanout-probe-main.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import http.client
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def now() -> float:
    return time.monotonic()


class Lane:
    def __init__(self, base_url: str, api_key: str, session: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.session = session
        self.model = model
        self.retries = 0

    def _request(self, path: str, payload: dict[str, Any] | None, timeout: float,
                 method: str | None = None) -> Any:
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                # Native lanes read the session from this header; the container lane also
                # accepts it and checks it against the body's ninfer_session.
                "X-NInfer-Session": self.session,
            },
        )
        # An SSH local forward occasionally resets the first connection after a port
        # transition; a closed-without-response connection never reached the handler.
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    return json.loads(response.read() or b"{}")
            except (http.client.RemoteDisconnected, ConnectionResetError) as error:
                if attempt == 2:
                    raise
                self.retries += 1
                print(f"transient reset on {path}: {error}; retrying", flush=True)
                time.sleep(2.0)
        raise AssertionError("unreachable")

    def respond(self, text_or_items: Any, previous: str | None, max_output: int,
                timeout: float = 1800.0, *,
                request_options: dict[str, Any] | None = None) -> tuple[dict[str, Any], float]:
        payload: dict[str, Any] = {
            "model": self.model,
            "input": text_or_items,
            "store": True,
            "temperature": 0,
            "max_output_tokens": max_output,
            "ninfer_session": self.session,
        }
        if previous is not None:
            payload["previous_response_id"] = previous
        if request_options:
            payload.update(request_options)
        started = now()
        document = self._request("/v1/responses", payload, timeout)
        return document, now() - started

    def checkpoint_status(self, timeout: float = 60.0) -> dict[str, Any]:
        return self._request("/v1/ninfer/checkpoints/status", None, timeout)

    def checkpoint_save(self, expected_records: int,
                        timeout: float = 900.0) -> tuple[dict[str, Any], float]:
        """Explicit save where the lane exposes it; otherwise wait for the automatic save.

        The container and 3090 trains accept ``POST /v1/ninfer/checkpoints``; the 4090
        durable v0.2 train only saves automatically, so there the step polls the status
        endpoint until an available generation covers ``expected_records`` stored responses
        and reports ``mode: automatic``.
        """
        started = now()
        try:
            document = self._request(
                "/v1/ninfer/checkpoints", {"session_sha256": self.session}, timeout)
            document.setdefault("mode", "explicit")
            return document, now() - started
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
        while now() - started < timeout:
            status = self.checkpoint_status()
            if (status.get("state") == "available"
                    and int(status.get("response_records") or 0) >= expected_records):
                status["mode"] = "automatic"
                return status, now() - started
            time.sleep(2.0)
        raise TimeoutError("automatic checkpoint did not cover the stored responses in time")

    def checkpoint_delete(self, timeout: float = 120.0) -> int:
        try:
            self._request("/v1/ninfer/checkpoints", {"session_sha256": self.session},
                          timeout, method="DELETE")
            return 200
        except urllib.error.HTTPError as error:
            return error.code

    def status(self, timeout: float = 60.0) -> dict[str, Any]:
        status = self._request("/v1/ninfer/status", None, timeout)
        lane_identity(status)
        return status

    def identity(self, timeout: float = 60.0) -> dict[str, Any]:
        return lane_identity(self.status(timeout))


# The subset of ``GET /v1/ninfer/status`` identity a receipt binds to: the exact binary, source,
# model, and resolved configuration that produced its numbers.
IDENTITY_KEYS = ("deployment_profile", "model_id", "model_artifact_sha256", "binary_sha256",
                 "upstream_base_sha", "patch_stack_sha", "source_dirty", "build_profile",
                 "config_sha256")


def validate_status(status: dict[str, Any]) -> None:
    """Accept the carried fork and rebased contracts, not a health/error response.

    Schema 2 keeps the identity/counter spellings. Its resource-budgeted cache
    capacities may be null, with reasons in unavailable_fields; do not turn those
    diagnostic values into zero or make them prerequisites for readiness.
    """
    if (status.get("artifact_type") != "ninfer_server_status"
            or type(status.get("schema_version")) is not int
            or status["schema_version"] not in (1, 2)
            or status.get("status") != "ok"):
        raise ValueError("unsupported or unavailable NInfer status")
    for group in ("identity", "runtime", "scheduler", "cache", "mtp"):
        if not isinstance(status.get(group), dict):
            raise ValueError(f"NInfer status omitted {group}")


def required_counter(group: dict[str, Any], key: str) -> int:
    value = group.get(key)
    if type(value) is not int or value < 0:
        raise ValueError(f"qualification requires a nonnegative integer {key}")
    return value


def lane_identity(status: dict[str, Any]) -> dict[str, Any]:
    validate_status(status)
    identity = status.get("identity") or {}
    for key in IDENTITY_KEYS:
        value = identity.get(key)
        if key == "source_dirty":
            if value is not False:
                raise ValueError("qualification requires clean source_dirty=false")
        elif not isinstance(value, str) or not value:
            raise ValueError(f"qualification requires identity.{key}")
    return {key: identity[key] for key in IDENTITY_KEYS}


def wait_ready(lane: Lane, deadline_seconds: float) -> float:
    started = now()
    while now() - started < deadline_seconds:
        try:
            lane.status(timeout=10.0)
            return now() - started
        except (urllib.error.URLError, urllib.error.HTTPError, OSError):
            time.sleep(3.0)
    raise TimeoutError("lane did not become ready after restart")


def verified_restart(lane: Lane, command: str) -> dict[str, Any]:
    """Restart the lane and prove it: the prefill counter resets and the identity is unchanged.

    A mangled restart command can exit 0 without restarting anything, and a launcher can bring
    up a different binary or configuration; either would make the receipt measure the wrong
    subject.
    """
    status_before = lane.status()
    before = required_counter(status_before["scheduler"], "computed_prefill_tokens")
    identity_before = lane_identity(status_before)
    started = now()
    subprocess.run(command, shell=True, check=True, capture_output=True, timeout=600)
    ready = wait_ready(lane, 600.0)
    status_after = lane.status()
    after = required_counter(status_after["scheduler"], "computed_prefill_tokens")
    if after >= before:
        raise RuntimeError("restart command returned but the lane's counters did not reset")
    identity_after = lane_identity(status_after)
    if identity_after != identity_before:
        changed = sorted(key for key in set(identity_before) | set(identity_after)
                         if identity_before.get(key) != identity_after.get(key))
        raise RuntimeError(f"the lane came back as a different subject ({', '.join(changed)} "
                           f"changed); the receipt would mix two binaries or configurations")
    return {"wall_s": round(now() - started, 3), "ready_after_s": round(ready, 2),
            "prefill_counter_before": before, "prefill_counter_after": after}


def reuse_classes(log_cmd: str, since_unix_ms: int) -> list[dict[str, Any]]:
    """Best-effort join: request_done records at/after the probe start."""
    result = subprocess.run(log_cmd, shell=True, capture_output=True, text=True,
                            encoding="utf-8", errors="strict", timeout=120)
    records: list[dict[str, Any]] = []
    for line in result.stdout.splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("event") != "request_done":
            continue
        if int(record.get("timestamp_unix_ms", 0)) < since_unix_ms:
            continue
        outcome = record.get("result", {}) or {}
        timings = record.get("timings_seconds", {}) or {}
        records.append({
            "reuse": outcome.get("prefix_reuse_path"),
            "reused_tokens": outcome.get("prefix_cache_hit_tokens"),
            "prompt_tokens": outcome.get("prompt_tokens"),
            "completion_tokens": outcome.get("completion_tokens"),
            "ttft_s": timings.get("ttft"),
        })
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lane", required=True, help="public lane label for the receipt")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--api-key-file", required=True, type=Path)
    parser.add_argument("--model", help="served model ID; default: the guide's RTX 5090 provider")
    parser.add_argument("--base-tokens", type=int, default=56000,
                        help="approximate synthetic base size in tokens")
    parser.add_argument("--branches", type=int, default=4)
    parser.add_argument("--post-restart-branches", type=int, default=None,
                        help="branches forked from the base id after the restart "
                             "(default: --branches)")
    parser.add_argument("--restart-cmd", help="optional shell command restarting the lane")
    parser.add_argument("--log-cmd", help="optional shell command printing request JSONL lines")
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--keep-session", action="store_true",
                        help="leave the probe session's checkpoints in the lane store")
    args = parser.parse_args()

    if args.model is None:
        from client_acceptance import documented_model_id
        args.model = documented_model_id("rtx5090-macos-client")
    api_key = args.api_key_file.read_text(encoding="utf-8").strip()
    session = hashlib.sha256(
        f"fleet-probe-{args.lane}-{dt.datetime.now(dt.UTC).isoformat()}".encode()).hexdigest()
    lane = Lane(args.base_url, api_key, session, args.model)
    identity = lane.identity()
    probe_started_ms = int(time.time() * 1000)

    steps: list[dict[str, Any]] = []

    def record(step: str, wall: float, extra: dict[str, Any] | None = None) -> None:
        entry: dict[str, Any] = {"step": step, "wall_s": round(wall, 3)}
        if extra:
            entry.update(extra)
        steps.append(entry)
        print(f"{step:>24}: {wall:7.2f} s  {json.dumps(extra or {}, default=str)[:120]}",
              flush=True)

    # Slice 1: large base + warm edit.
    filler = "Operations ledger entry %d: throughput nominal, cache warm, retrieval verified. "
    words_per_entry = 11
    entries = max(1, (args.base_tokens * 3 // 4) // words_per_entry)
    corpus = "".join(filler % index for index in range(entries))
    base_doc, base_wall = lane.respond(
        [{"role": "user", "content": [{"type": "input_text",
          "text": "Hold this operations ledger in context for later analysis; reply OK only.\n"
                  + corpus}]}],
        previous=None, max_output=40)
    base_id = base_doc["id"]
    record("base_prefill", base_wall,
           {"input_tokens": base_doc.get("usage", {}).get("input_tokens"), "id": base_id})

    edit_doc, edit_wall = lane.respond(
        "Summarize entry 3 in six words.", previous=base_id, max_output=80)
    record("warm_edit", edit_wall, {"id": edit_doc["id"]})

    save_doc, save_wall = lane.checkpoint_save(2)
    record("checkpoint_save", save_wall,
           {"mode": save_doc.get("mode"), "generation": save_doc.get("generation"),
            "bytes": save_doc.get("bytes"), "frontier": save_doc.get("frontier_tokens"),
            "response_records": save_doc.get("response_records")})

    # Slice 2: fanout from the base id.
    branch_ids: list[str] = []
    for index in range(args.branches):
        branch_doc, branch_wall = lane.respond(
            f"Branch role {index}: summarize entry {index + 5} in six words.",
            previous=base_id, max_output=80)
        branch_ids.append(branch_doc["id"])
        record(f"branch_{index}", branch_wall, {"id": branch_doc["id"]})

    # The restart must resume from state that is actually durable. Only the base and the warm
    # edit were saved above, so without a second explicit save the branch responses survive the
    # restart only if an automatic save happened to fire during the fanout - and a resume from a
    # branch id then fails with 404. Save the fanout frontier first, then restart.
    if args.restart_cmd:
        fanout_save_doc, fanout_save_wall = lane.checkpoint_save(2 + args.branches)
        record("fanout_save", fanout_save_wall,
               {"mode": fanout_save_doc.get("mode"),
                "generation": fanout_save_doc.get("generation"),
                "bytes": fanout_save_doc.get("bytes"),
                "frontier": fanout_save_doc.get("frontier_tokens")})

    # Slice 8: restart + resume. The restart is verified (counters reset, same identity) so a
    # mangled command that exits 0 without restarting cannot pass as a warm start.
    if args.restart_cmd:
        restart = verified_restart(lane, args.restart_cmd)
        record("restart", restart.pop("wall_s"), restart)

        resume_doc, resume_wall = lane.respond(
            "After the restart, summarize entry 9 in six words.",
            previous=branch_ids[-1] if branch_ids else base_id, max_output=80)
        record("post_restart_resume", resume_wall, {"id": resume_doc["id"]})

        post_branches = args.branches if args.post_restart_branches is None else args.post_restart_branches
        for index in range(post_branches):
            branch_doc, branch_wall = lane.respond(
                f"Post-restart branch role {index}: summarize entry {index + 20} in six words.",
                previous=base_id, max_output=80)
            record(f"post_restart_branch_{index}", branch_wall,
                   {"id": branch_doc["id"],
                    "input_tokens": branch_doc.get("usage", {}).get("input_tokens")})

        save2_doc, save2_wall = lane.checkpoint_save(3 + args.branches + post_branches)
        record("post_restart_save", save2_wall,
               {"mode": save2_doc.get("mode"), "generation": save2_doc.get("generation"),
                "frontier": save2_doc.get("frontier_tokens")})

    cleanup_status = lane.checkpoint_delete() if not args.keep_session else None
    record("session_delete", 0.0, {"status": cleanup_status})

    server_side: list[dict[str, Any]] = []
    if args.log_cmd:
        try:
            server_side = reuse_classes(args.log_cmd, probe_started_ms)
        except Exception as error:  # noqa: BLE001 - best-effort join
            print(f"log join failed: {error}", file=sys.stderr)

    by_step = {entry["step"]: entry for entry in steps}
    hot = sorted(entry["wall_s"] for entry in steps if entry["step"].startswith("branch_"))
    warm = sorted(entry["wall_s"] for entry in steps
                  if entry["step"].startswith("post_restart_branch_")
                  and entry["step"] != "post_restart_branch_0")
    summary = {
        "template_input_tokens": by_step["base_prefill"].get("input_tokens"),
        "cold_prefill_s": by_step["base_prefill"]["wall_s"],
        "checkpoint_save_s": by_step["checkpoint_save"]["wall_s"],
        "checkpoint_bytes": by_step["checkpoint_save"].get("bytes"),
        "hot_fork_median_s": hot[len(hot) // 2] if hot else None,
        # One fork re-prefilling from root (a device-state slot short) hides behind the median.
        "hot_fork_max_s": hot[-1] if hot else None,
        "restart_ready_s": by_step.get("restart", {}).get("ready_after_s"),
        "post_restart_resume_s": by_step.get("post_restart_resume", {}).get("wall_s"),
        "warm_start_first_fork_s": by_step.get("post_restart_branch_0", {}).get("wall_s"),
        "warm_start_fork_median_s": warm[len(warm) // 2] if warm else None,
        "warm_start_fork_max_s": warm[-1] if warm else None,
    }
    receipt = {
        "artifact_type": "omp_ninfer_fleet_fanout_probe",
        "schema_version": 3,
        "lane": args.lane,
        "identity": identity,
        "generated_utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "base_tokens_requested": args.base_tokens,
        "branches": args.branches,
        "post_restart_branches": (args.branches if args.post_restart_branches is None
                                  else args.post_restart_branches) if args.restart_cmd else 0,
        "summary": summary,
        "steps": steps,
        "server_reuse_records": server_side,
        "transient_retries": lane.retries,
    }
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        print(f"receipt written: {args.receipt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
