#!/usr/bin/env python3
"""Container-lane profile gates for the RTX 5090: long-context, decode, agent protocol, restart.

Runs against a lifecycle-started candidate container through a loopback tunnel and writes one
receipt with the same gate names as ``releases/<version>/qualification/rtx5090.json``. The fanout
acceptance runs separately through ``scripts/fleet_probe.py`` and is bound by reference. Every
number is measured in this process; nothing is inherited.

--request-options-json takes a JSON object with optional prefill, decode, and protocol objects.
Each applies only to that gate's inference requests. Omit the flag to keep the frozen request
wire; supplied options are recorded in the receipt.

Example:
  python3 scripts/qualify_rtx5090_profile.py --base-url http://127.0.0.1:18191 \
    --api-key-file ~/.omp/agent/ninfer-5090.key --model q38-ninfer \
    --long-fixture ../ninfer/examples/cli/messages/long_niah_128k.json \
    --restart-cmd "ssh rtx5090-win-a wsl.exe -d Ubuntu-24.04 -e docker restart ninfer-5090-v048c" \
    --log-cmd "ssh rtx5090-win-a wsl.exe -d Ubuntu-24.04 -e cat /path/to/window/requests-*.jsonl" \
    --vram-cmd "ssh rtx5090-win-a wsl.exe -d Ubuntu-24.04 -e nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits" \
    --receipt docs/measurements/2026-09-05-rtx5090-v048-profile-gates.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
import sys
import urllib.error
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _probe_request_options import add_request_options_argument, request_options_binding  # noqa: E402
from fleet_probe import IDENTITY_KEYS, Lane, now, required_counter, wait_ready  # noqa: E402
from release_profiles import QWEN4_LONG_CONTEXT_LOG_SCHEMA, uses_qwen4_long_context  # noqa: E402
import spec_cost_pins as pins
from restore_probe import output_text  # noqa: E402
from run_mtp_ablation import AblationError, request_identity, request_log_schema, require_terminal_log_schema  # noqa: E402

REQUEST_GATES = ("prefill", "decode", "protocol")
EXPECTED_LONG = "ORCHID=493817; COLOR=COBALT"
DECODE_PROMPT = (
    "Write a detailed technical design document for a durable, restart-safe session checkpoint "
    "store used by a local LLM inference server. Cover the on-disk layout, generation manifests, "
    "atomic publication, integrity verification, quota reclamation, lazy restore, and the failure "
    "modes of each stage, with concrete pseudocode for every component. Be exhaustive."
)


def run_cmd(cmd: str, timeout: float) -> str:
    completed = subprocess.run(cmd, shell=True, check=True, capture_output=True, timeout=timeout)
    return completed.stdout.decode("utf-8", errors="strict")


def vram_mib(cmd: str | None) -> int | None:
    if not cmd:
        return None
    try:
        return int(run_cmd(cmd, 60).strip().splitlines()[0])
    except Exception:  # noqa: BLE001 - sampling must never fail a gate
        return None


def request_log_records(log_cmd: str) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    starts = {}
    records = []
    for line in run_cmd(log_cmd, 300).splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict):
            continue
        if record.get("event") == "request_done":
            records.append(record)
        elif record.get("event") == "server_start" and isinstance(instance := record.get("server_instance_id"), str):
            starts[instance] = record
    return starts, records


def prefill_log_schema(record: dict[str, Any] | None, starts: dict[str, dict[str, Any]],
                       identity: dict[str, Any], prefill: dict[str, Any]) -> int:
    if record is None:
        raise AblationError("request log omitted the qualification prefill")
    instance = record.get("server_instance_id")
    start = starts.get(instance) if isinstance(instance, str) else None
    logged_identity = start.get("identity") if start is not None else None
    if (start is None or not isinstance(logged_identity, dict)
            or any(logged_identity.get(key) != identity[key] for key in IDENTITY_KEYS)):
        raise AblationError("qualification prefill log has no server_start matching the runtime identity")
    schema = request_log_schema(start)
    require_terminal_log_schema(record, start)
    if any(record.get("result", {}).get(key) != prefill[key] for key in ("prompt_tokens", "completion_tokens")):
        raise AblationError("qualification prefill log does not match generation usage")
    return schema


def find_decode_record(records: list[dict[str, Any]], prompt_tokens: int | None,
                       completion_tokens: int | None) -> dict[str, Any] | None:
    # Historical request logs do not echo the client ID; match the exact token shape.
    for record in reversed(records):
        result = record.get("result", {})
        if (result.get("prompt_tokens") == prompt_tokens
                and result.get("completion_tokens") == completion_tokens):
            return record
    return None


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def near_ceiling_prompt_band(window: int) -> tuple[int, int]:
    """Match the counted fixture builder's window minus reserve, approached from below."""
    target = window - 4096
    return target - 256, target


def gate_long_context(lane: Lane, fixture: Path, vram_cmd: str | None, *,
                      request_options: dict[str, Any] | None = None,
                      minimum_prompt_tokens: int = 0, maximum_context_tokens: int | None = None,
                      prompt_band: tuple[int, int] | None = None,
                      request_id: str | None = None) -> dict[str, Any]:
    fixture_data = json.loads(fixture.read_text(encoding="utf-8"))
    counted = isinstance(fixture_data, dict) and fixture_data.get("artifact_type") == "omp_ninfer_counted_responses_fixture"
    expected, expected_count = EXPECTED_LONG, None
    if counted:
        if request_options:
            raise ValueError("counted fixture prefill cannot override the counted request")
        if maximum_context_tokens is not None and maximum_context_tokens != fixture_data["maximum_context_tokens"]:
            raise ValueError("counted fixture ceiling must match the candidate context ceiling")
        maximum_context_tokens = fixture_data["maximum_context_tokens"]
        minimum_prompt_tokens = max(minimum_prompt_tokens, fixture_data["minimum_prompt_tokens"])
        expected, expected_count = fixture_data["expected_output"], fixture_data["counted_prompt_tokens"]
        if fixture_data["request"]["model"] != lane.model:
            raise ValueError("counted fixture must use the candidate model")
        payload = {**fixture_data["request"], "max_output_tokens": 128, "temperature": 0, "store": False}
        path = "/v1/responses"
    else:
        payload = {"model": lane.model, "messages": fixture_data, "max_completion_tokens": 128,
                   "temperature": 0, "reasoning_effort": "none"}
        path = "/v1/chat/completions"
    if prompt_band is not None:
        minimum_prompt_tokens = max(minimum_prompt_tokens, prompt_band[0])
    if request_id is not None:
        payload.update(ninfer_session=lane.session, ninfer_request_id=request_id)
    started = now()
    if request_options:
        payload.update(request_options)
    document = lane._request(path, payload, timeout=1800.0)
    elapsed = now() - started
    content = output_text(document).strip() if counted else document["choices"][0]["message"]["content"].strip()
    usage = ({"prompt_tokens": document["usage"]["input_tokens"], "completion_tokens": document["usage"]["output_tokens"]}
             if counted else document["usage"])
    completion_budget = payload["max_output_tokens" if counted else "max_completion_tokens"]
    if counted:
        completion_budget = max(completion_budget, fixture_data["reserved_tokens"])
    count_matches = expected_count is None or usage["prompt_tokens"] == expected_count
    size_passed = (usage["prompt_tokens"] >= minimum_prompt_tokens
                   and (prompt_band is None or (type(usage["prompt_tokens"]) is int
                                                and usage["prompt_tokens"] <= prompt_band[1]))
                   and (maximum_context_tokens is None
                        or usage["prompt_tokens"] + completion_budget <= maximum_context_tokens))
    return {
        "status": "passed" if content == expected and size_passed and count_matches else "failed",
        "fixture_sha256": sha256_file(fixture),
        "minimum_prompt_tokens": minimum_prompt_tokens,
        "maximum_context_tokens": maximum_context_tokens,
        "context_size_passed": size_passed,
        "counter_matches_generation": count_matches,
        "prompt_tokens": usage["prompt_tokens"],
        "completion_tokens": usage["completion_tokens"],
        "exact_output": content == expected,
        "output": content,
        "wall_s": round(elapsed, 3),
        "tokens_per_second_wall": round(usage["prompt_tokens"] / elapsed, 1),
        "vram_used_mib_after": vram_mib(vram_cmd),
    }


def gate_decode(lane: Lane, request_id: str, *,
                request_options: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = {
        "model": lane.model,
        "input": DECODE_PROMPT,
        "store": False,
        "temperature": 0,
        "max_output_tokens": 2048,
        "ninfer_session": lane.session,
        "ninfer_request_id": request_id,
    }
    if request_options:
        payload.update(request_options)
    started = now()
    document = lane._request("/v1/responses", payload, 1800.0)
    elapsed = now() - started
    usage = document.get("usage", {})
    return {
        "request_id": request_id,
        "prompt_tokens": usage.get("input_tokens"),
        "completion_tokens": usage.get("output_tokens"),
        "wall_s": round(elapsed, 3),
        "completion_tokens_per_second_wall": round(usage.get("output_tokens", 0) / elapsed, 2),
    }


def gate_agent_protocol(lane: Lane, restart_cmd: str | None, *,
                        request_options: dict[str, Any] | None = None,
                        pin_sha: str | None = None, prior_identity: dict | None = None) -> dict[str, Any]:
    def respond(text: str, previous: str | None = None) -> dict[str, Any]:
        document, _ = lane.respond(text, previous, 16, request_options=request_options)
        return document

    base = respond("You are a build assistant. Reply with the single word READY.")
    fork_a = respond("Fork A: reply with the single word ALPHA.", base["id"])
    fork_b = respond("Fork B: reply with the single word BRAVO.", base["id"])
    forks = [fork_a["id"], fork_b["id"]]

    def delete(response_id: str) -> int:
        try:
            lane._request(f"/v1/responses/{response_id}", None, 120.0, method="DELETE")
            return 200
        except urllib.error.HTTPError as error:
            return error.code

    def continue_status(response_id: str) -> tuple[int, str | None]:
        try:
            respond("Continue: reply with the single word CHARLIE.", response_id)
            return 200, None
        except urllib.error.HTTPError as error:
            body = error.read().decode(errors="replace")
            code = None
            try:
                code = json.loads(body).get("error", {}).get("code")
            except json.JSONDecodeError:
                pass
            return error.code, code

    # Both siblings are alive here. Deleting one first releases the long anchor they share, which
    # is why the delete sequence below never exercised this: a continuation taken while the other
    # sibling still holds that anchor was charged for its residency and answered HTTP 500
    # (alphastorm/ninfer#43). This is the ordinary two-subagent fanout shape.
    live_sibling_status, live_sibling_code = continue_status(fork_b["id"])
    parent_delete_status = delete(fork_a["id"])
    deleted_status, deleted_code = continue_status(fork_a["id"])
    survivor_status, _ = continue_status(fork_b["id"])
    post_restart_deleted_status = None
    pin = {}
    if restart_cmd:
        subprocess.run(restart_cmd, shell=True, check=True, capture_output=True, timeout=600)
        wait_ready(lane, 600.0)
        if pin_sha:
            after = lane.status()
            pins.require(after.get("identity") == prior_identity, "qualification restart changed runtime identity")
            pin["spec_cost_table"] = pins.observe(after.get("speculative"), pin_sha)
        post_restart_deleted_status, _ = continue_status(fork_a["id"])
    passed = (live_sibling_status == 200 and parent_delete_status == 200 and deleted_status == 404
              and deleted_code == "previous_response_not_found" and survivor_status == 200
              and (post_restart_deleted_status in (None, 404)))
    return {
        "status": "passed" if passed else "failed",
        "authenticated_session_identity": True,
        "stateful_continuation": True,
        "forks": len(forks),
        "parent_delete_status": parent_delete_status,
        "deleted_continuation_status": deleted_status,
        "deleted_continuation_error_code": deleted_code,
        "post_restart_deleted_continuation_status": post_restart_deleted_status,
        "no_resurrection": post_restart_deleted_status == 404 if restart_cmd else None,
        "surviving_descendant_continued": survivor_status == 200,
        "live_sibling_continuation_status": live_sibling_status,
        "live_sibling_continuation_error_code": live_sibling_code,
        **pin,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--api-key-file", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--long-fixture", type=Path, required=True)
    parser.add_argument("--minimum-prompt-tokens", type=int, default=0,
                        help="fail the long-context gate if server usage reports fewer prompt tokens")
    parser.add_argument("--maximum-context-tokens", type=int,
                        help="candidate context ceiling, including reserved completion tokens")
    parser.add_argument("--restart-cmd")
    parser.add_argument("--spec-cost-table-sha256", help="require this pin to load strictly before and after restart")
    parser.add_argument("--hardware-id-sha256", help="independently observed GPU custody digest for a pinned run")
    parser.add_argument("--log-cmd", help="command printing JSONL; required for Qwen4 long context, "
                        "including server_start and the qualification prefill")
    parser.add_argument("--vram-cmd")
    parser.add_argument("--receipt", type=Path, required=True)
    add_request_options_argument(parser, gates=REQUEST_GATES)
    args = parser.parse_args()
    pin_sha = args.spec_cost_table_sha256
    if ((pin_sha is None) != (args.hardware_id_sha256 is None)
            or pin_sha is not None and (not pins.is_sha(pin_sha) or not pins.is_sha(args.hardware_id_sha256)
                                        or not args.restart_cmd)):
        parser.error("pinned qualification requires the table and GPU custody SHA-256 values and --restart-cmd")
    if (args.minimum_prompt_tokens < 0 or (args.maximum_context_tokens is not None
            and not 0 <= args.minimum_prompt_tokens <= args.maximum_context_tokens - 128)):
        parser.error("prompt floor must fit the context ceiling with 128 completion tokens reserved")
    api_key = Path(args.api_key_file).expanduser().read_text(encoding="utf-8").strip()
    binding = request_options_binding(args.request_options_json, api_key)
    options = args.request_options_json or {}
    stamp = dt.datetime.now(dt.UTC).isoformat()

    def lane_for(gate: str) -> Lane:
        # One session per gate: a session that holds a 130K chat context rejects a fresh
        # Responses lineage, and the gates are independent measurements anyway.
        return Lane(args.base_url, api_key,
                    hashlib.sha256(f"qualify-5090-{gate}-{stamp}".encode()).hexdigest(), args.model)

    lane = lane_for("status")
    status_before = lane.status()
    pin = pins.observe(status_before.get("speculative"), pin_sha)
    runtime = status_before["runtime"]
    window = runtime.get("max_context")
    long_context = uses_qwen4_long_context({"public_model_id": runtime.get("public_model_id"),
                                          "maximum_context_tokens": window})
    if long_context:
        if args.maximum_context_tokens is not None and args.maximum_context_tokens != window:
            parser.error("--maximum-context-tokens must match the running Qwen4 context ceiling")
        if not args.log_cmd:
            parser.error("Qwen4 long-context qualification requires --log-cmd")
    receipt: dict[str, Any] = {
        "artifact_type": "omp_ninfer_rtx5090_profile_gates",
        "schema_version": 1,
        "generated_utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "identity": status_before.get("identity"),
        "runtime": status_before.get("runtime"),
        "vram_used_mib_idle": vram_mib(args.vram_cmd),
        "gates": {},
    }
    if pin_sha:
        receipt.update(spec_cost_table=pin, hardware_id_sha256=args.hardware_id_sha256)
    if binding is not None:
        receipt["request_options"] = binding
    lanes = {gate: lane_for(gate) for gate in REQUEST_GATES}
    prefill_request = hashlib.sha256(f"prefill-{lanes['prefill'].session}".encode()).hexdigest() if long_context else None
    receipt["gates"]["prefill_curve"] = gate_long_context(
        lanes["prefill"], args.long_fixture, args.vram_cmd, request_options=options.get("prefill"),
        minimum_prompt_tokens=args.minimum_prompt_tokens,
        maximum_context_tokens=window if long_context else args.maximum_context_tokens,
        prompt_band=near_ceiling_prompt_band(window) if long_context else None, request_id=prefill_request)
    print("prefill_curve", json.dumps(receipt["gates"]["prefill_curve"]), flush=True)
    decode_request = hashlib.sha256(f"decode-{lanes['decode'].session}".encode()).hexdigest()
    receipt["gates"]["decode"] = gate_decode(lanes["decode"], decode_request, request_options=options.get("decode"))
    print("decode", json.dumps(receipt["gates"]["decode"]), flush=True)
    receipt["gates"]["agent_protocol"] = gate_agent_protocol(
        lanes["protocol"], args.restart_cmd, request_options=options.get("protocol"),
        pin_sha=pin_sha, prior_identity=status_before["identity"])
    print("agent_protocol", json.dumps(receipt["gates"]["agent_protocol"]), flush=True)
    starts, records = {}, []
    if args.log_cmd:
        try:
            starts, records = request_log_records(args.log_cmd)
        except (subprocess.SubprocessError, OSError) as error:
            receipt["log_join_error"] = str(error)[:300]
    decode_record = find_decode_record(
        records, receipt["gates"]["decode"]["prompt_tokens"], receipt["gates"]["decode"]["completion_tokens"])
    prefill = receipt["gates"]["prefill_curve"]
    if long_context:
        last = next((r for r in reversed(records) if request_identity(r) == prefill_request), None)
        try:
            schema = prefill_log_schema(last, starts, receipt["identity"], prefill)
            receipt["request_log_schema_version"] = schema
            if schema != QWEN4_LONG_CONTEXT_LOG_SCHEMA:
                receipt["log_join_error"] = f"expected request log schema {QWEN4_LONG_CONTEXT_LOG_SCHEMA}, observed {schema}"
        except AblationError as error:
            receipt.setdefault("log_join_error", str(error))
            last = None
    else:
        last = next((r for r in reversed(records)
                     if r.get("result", {}).get("prompt_tokens") == prefill["prompt_tokens"]), None)
    if last is not None:
        prefill.update({
            "server_prefix_cache_hit_tokens": last["result"].get("prefix_cache_hit_tokens"),
            "server_prefix_reuse_path": last["result"].get("prefix_reuse_path"),
            "server_computed_prefill_tokens": last["result"].get("computed_prefill_tokens"),
            "server_prefill_seconds": last.get("timings_seconds", {}).get("prefill"),
            "cold": required_counter(last["result"], "prefix_cache_hit_tokens") == 0,
        })
    if decode_record is not None:
        result = decode_record.get("result", {})
        timings = decode_record.get("timings_seconds", {})
        speculative = decode_record.get("speculative", {})
        drafted = required_counter(speculative, "drafted_tokens")
        rounds = required_counter(speculative, "rounds")
        accepted = required_counter(speculative, "accepted_tokens")
        receipt["gates"]["decode"].update({
            "server_completion_tokens": result.get("completion_tokens"),
            "server_decode_seconds": timings.get("decode"),
            "decode_tokens_per_second": (
                round(result["completion_tokens"] / timings["decode"], 2)
                if timings.get("decode") else None),
            "mtp_acceptance_rate": (
                round(accepted / drafted, 3) if drafted else None),
            "mtp_tokens_per_round": (
                round(result["completion_tokens"] / rounds, 2) if rounds else None),
            "speculative": speculative,
        })
    schema_passed = not long_context or receipt.get("request_log_schema_version") == QWEN4_LONG_CONTEXT_LOG_SCHEMA
    receipt["status"] = "passed" if schema_passed and all(
        g.get("status", "passed") == "passed" for g in receipt["gates"].values()) else "failed"
    receipt["vram_used_mib_final"] = vram_mib(args.vram_cmd)
    receipt["transient_retries"] = sum(l.retries for l in lanes.values())
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"receipt written: {args.receipt} status={receipt['status']}", flush=True)
    return 0 if receipt["status"] == "passed" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except urllib.error.HTTPError as error:
        print(f"HTTP {error.code} on {error.url}: {error.read().decode(errors='replace')[:800]}", file=sys.stderr)
        sys.exit(1)
    except ValueError as error:
        print(f"qualification refused: {error}", file=sys.stderr)
        sys.exit(1)
