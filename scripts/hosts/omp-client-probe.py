#!/usr/bin/env python3
"""Private structured live acceptance; never print credentials or raw model output.

Run preflight before opening a runtime window, live while reachable, then outage
with the same configured route unavailable. --dry-run has no filesystem effects.
Windows uses PowerShell's native argument dispatch, not a cmd.exe command string.
Preflight binds --version to the tested release manifest or --client-component.
Clients with per-model stateful compat (18.8.x and later) never receive PI_OPENAI_STATEFUL;
the historical 18.4.10 baseline still receives its required environment override.
--local-rehearsal labels candidate probes and never supplies qualification evidence.
The probe assumes no lane: every run names the provider and model selector that its
lane's documented provider step configures.
"""
import argparse
import base64
import collections
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import urllib.request

MARKER = "OMP_NINFER_TOOL_OK"
NONCE = "493817-205361"


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def runtime_identity(status, expected):
    assert (status.get("artifact_type") == "ninfer_server_status"
            and type(status.get("schema_version")) is int
            and status["schema_version"] in (1, 2)), "unsupported runtime status contract"
    if "status_schema_version" in expected:
        assert status["schema_version"] == expected["status_schema_version"], "runtime status schema mismatch"
    identity = status["identity"]
    for actual, wanted in (("binary_sha256", "server_binary_sha256"),
                           ("model_artifact_sha256", "model_sha256"),
                           ("config_sha256", "configuration_sha256")):
        assert isinstance(identity.get(actual), str) and identity[actual] == expected[wanted], \
            "served runtime identity mismatch: " + actual
    assert status["status"] == "ok" and identity.get("source_dirty") is False, "runtime not clean/healthy"
    if "configuration" in expected:
        configuration = expected["configuration"]
        assert status.get("scheduler", {}).get("max_concurrency") == configuration["concurrency"], \
            "served runtime concurrency mismatch"
        assert status.get("runtime", {}).get("max_context") == configuration["max_context"], \
            "served runtime context ceiling mismatch"
    return identity


def summarize(text):
    events = []
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    messages = [e.get("message", {}) for e in events if e.get("type") == "message_end"]
    # agent_end is an independent source of final messages, not another turn.
    all_messages = messages + [m for e in events if e.get("type") == "agent_end" for m in e.get("messages", [])]
    calls, results, texts = [], [], []
    for message in messages:
        content = message.get("content", [])
        if not isinstance(content, list):
            content = []
        if message.get("role") == "assistant":
            texts.append("".join(c.get("text", "") for c in content if c.get("type") == "text"))
            calls.extend({"id": c.get("id"), "name": c.get("name")} for c in content if c.get("type") == "toolCall")
        if message.get("role") == "toolResult":
            results.append({"toolCallId": message.get("toolCallId"), "toolName": message.get("toolName"),
                            "isError": message.get("isError"), "marker_observed": MARKER in json.dumps(content)})
    linked = [r for r in results if not r["isError"] and r["marker_observed"] and any(c["id"] == r["toolCallId"] and c["name"] == "read" for c in calls)]
    errors = [m["errorMessage"] for m in all_messages if m.get("errorMessage")]
    errors.extend(str(e.get("error", e.get("message", ""))) for e in events if e.get("type") == "error")
    return {"event_counts": dict(collections.Counter(e.get("type", "untyped") for e in events)),
            "typed_tool_calls": calls, "typed_tool_results": results, "linked_tool_results": len(linked),
            "typed_read_tool_calls": sum(c["name"] == "read" for c in calls),
            "tool_result_marker": bool(linked), "final_text": texts[-1].strip() if texts else "",
            "assistant_response_observed": any(t.strip() for t in texts) or bool(calls),
            "providers": sorted({m["provider"] for m in all_messages if m.get("provider")}),
            "models": sorted({m["model"] for m in all_messages if m.get("model")}),
            "errors": sorted(set(errors)), "agent_end": any(e.get("type") == "agent_end" for e in events)}


def launch(argv, cwd, timeout, environment):
    if os.name == "nt":
        # Avoid the historical cmd wrapper which split a prompt into multiple turns.
        quote = lambda s: "'" + str(s).replace("'", "''") + "'"
        arguments = ",".join(quote(s) for s in argv[1:])
        source = ("$ErrorActionPreference='Continue'; [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
                  "$a=@(" + arguments + "); & " + quote(argv[0]) + " @a; exit $LASTEXITCODE")
        argv = ["powershell.exe", "-NoProfile", "-EncodedCommand", base64.b64encode(source.encode("utf-16le")).decode()]
    # A client never reads the probe's stdin. OMP 18.4.0's print mode reads piped stdin to EOF
    # before its first request, and a probe run over ssh from a terminal that never closes has a
    # stdin that never ends: v0.9.0's second RTX 5090 window hung there.
    return subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                          errors="strict", timeout=timeout, env=environment)


def expected_client_version(clone, release, client_component=None):
    manifest_path = Path(client_component) if client_component else Path(clone) / "releases" / release / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read client version from {manifest_path}: {error}") from error
    try:
        omp = manifest["omp"] if client_component else manifest["components"]["omp"]
        version = omp["distribution_version"]
    except (KeyError, TypeError) as error:
        raise ValueError(f"{manifest_path}: components.omp.distribution_version is missing") from error
    if not isinstance(version, str) or not version.strip():
        raise ValueError(f"{manifest_path}: components.omp.distribution_version must be a non-empty string")
    return "omp/" + version


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("release", "candidate", "output", "binary", "clone", "platform", "profile"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--phase", choices=("preflight", "live", "outage"), required=True)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--model", required=True, help="provider/model selector the lane's documented provider step configures")
    parser.add_argument("--endpoint", default="http://127.0.0.1:18089/v1")
    parser.add_argument("--key-file")
    parser.add_argument("--expected-runtime")
    parser.add_argument("--vision-image")
    parser.add_argument("--client-component", help="verified upstream client descriptor; overrides only the client identity")
    parser.add_argument("--local-rehearsal", action="store_true", help="label an unqualified candidate probe, not acceptance")
    parser.add_argument("--dry-run", action="store_true")
    a = parser.parse_args()
    if a.local_rehearsal and not a.client_component:
        parser.error("--local-rehearsal requires --client-component")
    expected_version = expected_client_version(a.clone, a.release, a.client_component)
    # Host drivers may copy this probe out of scripts/hosts; --clone is its source tree.
    sys.path.insert(0, str(Path(a.clone) / "scripts"))
    from omp_client_environment import client_environment, stateful_environment
    environment = client_environment(expected_version)
    if a.dry_run:
        print(json.dumps({"status": "dry-run", "phase": a.phase, "platform": a.platform,
                          "expected_client_version": expected_version,
                          "environment": stateful_environment(environment),
                          "evidence_kind": "local rehearsal" if a.local_rehearsal else "client acceptance",
                          "effects": "none", "output": a.output, "checks": ["typed read/result", "exact marker", "exact continuation nonce", "provider/model isolation", "served runtime identity"]}))
        return
    out, clone = Path(a.output), Path(a.clone)
    receipt_path = out / "receipt.json"
    projected_environment = stateful_environment(environment)
    if receipt_path.exists():
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        if (receipt.get("expected_client_version") != expected_version
                or receipt.get("environment") != projected_environment):
            parser.error("preflight client contract changed or is missing; use a fresh output directory")
    else:
        if a.phase != "preflight":
            parser.error("live and outage phases require a passed preflight in this output directory")
        out.mkdir(parents=True, exist_ok=True)
        receipt = {
        "release": a.release, "candidate": a.candidate, "platform": a.platform, "started_utc": now(),
        "phases": {}, "live_acceptance": {}, "execution_context": {"kernel": platform.release(),
        "wsl_distro_name_present": bool(os.environ.get("WSL_DISTRO_NAME")),
        "wsl_interop_present": bool(os.environ.get("WSL_INTEROP")), "environment_erased": False,
        "native_linux_os_qualification_claimed": False},
        "expected_client_version": expected_version, "environment": projected_environment,
        "stateful_source": "environment" if "PI_OPENAI_STATEFUL" in environment else "per-model compat"}
    if a.phase != "preflight" and receipt.get("preflight", {}).get("status") != "passed":
        parser.error("live and outage phases require a passed preflight in this output directory")
    if a.local_rehearsal:
        receipt.update(evidence_kind="local rehearsal", qualification_claimed=False)
    def save():
        receipt["updated_utc"] = now()
        receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    def call(name, args, timeout=210):
        result = launch([a.binary, *args], out, timeout, environment)
        (out / (name + ".jsonl")).write_text(result.stdout, encoding="utf-8")
        (out / (name + ".stderr")).write_text(result.stderr, encoding="utf-8")
        summary = summarize(result.stdout)
        summary["returncode"] = result.returncode
        receipt["phases"][name] = summary
        save()
        return summary
    def only_selected(result):
        return result["providers"] == [a.provider] and all(m == a.model.split("/", 1)[-1] for m in result["models"]) and bool(result["models"])
    def live_ok(result):
        assert result["returncode"] == 0 and not result["errors"] and result["agent_end"] and only_selected(result), "exit/events/error/provider/model acceptance failed"
    try:
        if a.phase == "preflight":
            result = launch([a.binary, "--version"], out, 30, environment)
            receipt["omp_version"] = result.stdout.strip()
            assert result.returncode == 0 and receipt["omp_version"] == expected_version, f"client version mismatch: expected {expected_version}, observed {receipt['omp_version']!r}"
            result = launch([a.binary, "--help"], out, 30, environment)
            (out / "help.txt").write_text(result.stdout + result.stderr, encoding="utf-8")
            assert result.returncode == 0 and "--mode" in result.stdout and "--session-dir" in result.stdout, "client help contract unavailable"
            args = ["-p", "--model", a.model, "Use the read tool to read marker.txt. Return only its exact single line."]
            result = launch([sys.executable, "-c", "import json,sys;print(json.dumps(sys.argv[1:]))", *args], out, 30, environment)
            assert result.returncode == 0 and json.loads(result.stdout) == args, "prompt argv was split"
            receipt["preflight"] = {"status": "passed", "version": receipt["omp_version"], "argv_count": len(args), "argv_exact": True}
        elif a.phase == "outage":
            result = call("fail-closed", ["-p", "--no-session", "--mode", "json", "--max-time", "20s", "--model", a.model, "Return LOCAL_ONLY."], 45)
            assert result["returncode"] != 0 and not result["assistant_response_observed"] and result["errors"] and only_selected(result), "fail-closed exit/no-response/error/provider/model proof failed"
            receipt["live_acceptance"]["fail_closed"] = {"exit_code": result["returncode"], "no_model_response": True,
                "only_selected_local_provider_observed": True, "providers": result["providers"], "models": result["models"],
                "errors": result["errors"], "endpoint": a.endpoint, "method": "configured route unavailable; no provider configuration changes"}
        else:
            assert a.key_file, "live phase requires --key-file"
            if a.expected_runtime:
                expected = json.loads(Path(a.expected_runtime).read_text(encoding="utf-8"))
            else:
                authority = json.loads((clone / "compatibility.json").read_text(encoding="utf-8"))
                expected = next(p["runtime"] for p in authority["profiles"] if p["id"] == a.profile)
            manifest_path = clone / "releases" / a.release / "manifest.json"
            manifest = json.loads(manifest_path.read_bytes()) if manifest_path.is_file() else {}
            pin_sha = None
            if "spec_cost_table" in manifest:
                if not (clone / "scripts" / "spec_cost_pins.py").is_file():
                    raise ValueError("candidate release requests a spec cost table, but its checkout lacks scripts/spec_cost_pins.py")
                from spec_cost_pins import observe, runtime_table_digest

                pin_sha = runtime_table_digest(manifest, expected, container_only=not a.expected_runtime)
            key = Path(a.key_file).read_text(encoding="utf-8").strip()
            request = urllib.request.Request(a.endpoint.rstrip("/") + "/ninfer/status", headers={"Authorization": "Bearer " + key})
            with urllib.request.urlopen(request, timeout=15) as response:
                status = json.load(response)
            identity = runtime_identity(status, expected)
            speculative = status.get("speculative")
            pin_outcome = None
            if pin_sha is not None:
                pin_outcome = observe(speculative, pin_sha)
            elif speculative is not None and not (
                isinstance(speculative, dict) and speculative.get("state") == "unpinned"
                and speculative.get("on_refusal") == "error" and speculative.get("costs_pinned") is False
                and all(field in speculative and speculative[field] is None
                        for field in ("expected_sha256", "loaded_sha256", "refusal_reason"))
            ):
                raise ValueError("authenticated status reported an unsolicited spec cost table outcome")
            receipt["runtime_identity_observed"] = identity
            (out / "marker.txt").write_text(MARKER + "\n", encoding="utf-8")
            base = ["-p", "--auto-approve", "--mode", "json", "--model", a.model, "--max-time", "180s"]
            tool = call("tool", [*base, "--no-session", "--tools", "read", "Use the read tool to read marker.txt. Return only its exact single line, without quotes or formatting."])
            live_ok(tool)
            assert tool["typed_read_tool_calls"] == 1 and tool["linked_tool_results"] == 1 and tool["final_text"] == MARKER, "typed read/linked result/exact final marker failed"
            state = call("state", [*base, "--session-dir", str(out / "sessions"), f"Remember the nonce {NONCE} for my next turn. Reply OK only."])
            live_ok(state)
            continuation = call("continuation", ["-p", "--auto-approve", "--mode", "json", "--max-time", "180s", "--session-dir", str(out / "sessions"), "--continue", "Return the exact nonce from the prior turn verbatim, character for character. Do not correct or change its spelling. Return nothing else."])
            live_ok(continuation)
            assert continuation["final_text"] == NONCE, "continuation did not return exact nonce"
            live = receipt["live_acceptance"]
            if pin_outcome is None:
                live.pop("spec_cost_table", None)
            else:
                live["spec_cost_table"] = pin_outcome
            live.update({"omp_version": receipt.get("omp_version", ""), "event_counts": tool["event_counts"],
                "typed_read_tool_calls": tool["typed_read_tool_calls"], "linked_tool_results": tool["linked_tool_results"],
                "tool_result_marker": tool["tool_result_marker"], "exact_visible_final_answer": tool["final_text"] == MARKER,
                "agent_end": tool["agent_end"], "continuation_exact_nonce": continuation["final_text"] == NONCE,
                "runtime_identity_bound": True, "runtime_server_binary_sha256": identity["binary_sha256"],
                "runtime_configuration_sha256": identity["config_sha256"], "model_sha256": identity["model_artifact_sha256"],
                "providers": tool["providers"], "models": tool["models"], "raw_transcript_included": False})
            if a.vision_image:
                vision = call("vision", [*base, "--no-session", "@" + a.vision_image, "Describe the visible image in one sentence."])
                live_ok(vision)
                assert vision["final_text"], "vision produced no visible answer"
                live["vision_observed"] = True
                live["vision_input_sha256"] = hashlib.sha256(Path(a.vision_image).read_bytes()).hexdigest()
            receipt["status"] = "passed" if live.get("fail_closed", {}).get("no_model_response") else "live-passed-awaiting-outage"
        if a.phase == "outage":
            receipt["status"] = "passed" if receipt["live_acceptance"].get("continuation_exact_nonce") else "outage-passed-awaiting-live"
    except BaseException as error:
        receipt["status"] = "failed"
        receipt["first_failing_boundary"] = str(error)
        raise
    finally:
        save()
    print(json.dumps({"status": receipt.get("status", "preflight-passed"), "phase": a.phase, "receipt": str(receipt_path)}))


if __name__ == "__main__":
    main()
