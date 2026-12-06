"""Reduce a frozen RTX 5090 model or long-context comparison without contacting a host."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import statistics
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import quality_screen as quality
import redaction_screen
import speed_gate
import spec_cost_pins as pins
from speed_gate import ORDER, digest, positive_number, require_sha256

ROOT = Path(__file__).resolve().parents[1]
SCREEN = quality.FROZEN_SCREEN_IDS
SUBSET = SCREEN[:80]
ROLES = [case + ".v0" for case in quality.FROZEN_CASE_IDS]
IDS = {"screen": SCREEN, "determinism": SUBSET, "roles": ROLES}
ARM = {"A": "incumbent", "B": "candidate"}
JOBS = [(f"{arm}_{kind}", arm, kind) for arm in ARM for kind in ("screen", "determinism")]
JOBS += [(f"{arm}{index}", arm, "roles") for index, arm in enumerate(ORDER)]
EXECUTOR = {"reasoning_level": "low", "reasoning_wire": "top-level", "reasoning_token_headroom": 8192,
            "concurrency": 1, "transport": "raw-http", "max_output_tokens": 1024,
            "sampling": {"temperature": 0, "top_p": None, "seed": None}}
RULE = {"id": "model-change upgrade-confirmation v1",
        "blocking": ["capture-validity", "same-hardware-custody", "zero-new-secret-leaks", "within-model-determinism"],
        "publish_with_disposition": ["EXP-085", "protected-categories", "task-wall", "per-role-TTFT"],
        "maximum_total_wall_ratio": 1.10,
        "ttft_absolute_slack_ms": 250, "ttft_relative_slack": 0.25}
SCORERS = {"_qual.py", "run_qualification.py", "score_qualification.py"}
CLASSES = {"reg": "regression-contract", "log": "log-triage", "repo": "repository-evidence",
           "worklog": "work-log-extraction", "struct": "structured-output"}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def tools(*, pinned=False):
    sources = (__file__, quality.__file__, redaction_screen.__file__, speed_gate.__file__)
    if pinned:
        sources += (pins.__file__,)
    return {path.name: file_sha(path) for path in map(Path, sources)}


def comparison_subjects_differ(old, new):
    if old["model_id"] != new["model_id"] and old["model_artifact_sha256"] != new["model_artifact_sha256"]:
        return True
    return (old["model_id"] == new["model_id"] == "q4-ninfer"
            and old["model_artifact_sha256"] == new["model_artifact_sha256"]
            and (old["config_sha256"] != new["config_sha256"]
                 or old.get("spec_cost_capture_sha256") != new.get("spec_cost_capture_sha256"))
            and old["profile_sha256"] != new["profile_sha256"])


def validate_plan(plan, root, pin_root=None):
    check(plan["mode"] == "model-change" and plan["lane"] == "rtx5090" and
          plan["schema_version"] == 1 and plan["phase"] in ("bring-up", "release-qualification"),
          "expected an RTX 5090 model-change plan")
    if plan["phase"] == "release-qualification" or plan["founder_decision_sha256"] is not None:
        require_sha256(plan["founder_decision_sha256"], "founder decision")
    require_sha256(plan["screen_inputs_sha256"], "frozen resolved screen inputs")
    require_sha256(plan["hardware_id_sha256"], "frozen physical GPU identity")
    for key, names in (("prompts_sha256", IDS), ("scorers_sha256", SCORERS)):
        check(set(plan[key]) == set(names), f"incomplete {key}")
        for name, value in plan[key].items():
            require_sha256(value, name)
    subjects = plan["subjects"]
    check(set(subjects) == set(ARM.values()), "need incumbent and candidate subjects")
    pinned = any("spec_cost_table_sha256" in subject for subject in subjects.values())
    check(plan["tools_sha256"] == tools(pinned=pinned) and plan["rule"] == RULE, "method changed since freeze")
    for subject in subjects.values():
        fields = {"model_artifact_sha256", "binary_sha256", "config_sha256", "profile_sha256"}
        if "spec_cost_table_sha256" in subject:
            fields |= pins.PIN_FIELDS
        check(set(subject) == fields | {"model_id", "source_commit", "image_reference"},
              "unexpected subject fields")
        for field in fields:
            require_sha256(subject[field], field)
        check(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", subject["model_id"]) and
              re.fullmatch(r"[0-9a-f]{40}", subject["source_commit"]) and
              re.fullmatch(r"ghcr\.io/alphastorm/[a-z0-9._/-]+@sha256:[0-9a-f]{64}",
                           subject["image_reference"]), "invalid model, source or image identity")
    old, new = (subjects[name] for name in ARM.values())
    check(comparison_subjects_differ(old, new),
          "model-change requires a different public model and weight artifact, or distinct configurations of Qwen4")
    release = plan["predecessor_release"]
    check(all(re.fullmatch(r"v\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", plan[k])
              for k in ("predecessor_release", "release")) and plan["release"] != release,
          "invalid release/predecessor pair")
    path = root / "releases" / release / "manifest.json"
    check(file_sha(path) == plan["predecessor_manifest_sha256"], "predecessor manifest hash differs")
    manifest = load(path)
    engine, runtime = manifest["components"]["ninfer"], manifest["runtime_identity"]
    published = {"image_reference": engine["oci_reference"], "source_commit": engine["source_commit"],
                 "binary_sha256": engine["server_binary_sha256"], "model_id": runtime["public_model_id"],
                 "config_sha256": runtime["configuration_sha256"],
                 "model_artifact_sha256": manifest["components"]["model"]["artifact_sha256"]}
    check(manifest["release"] == release and manifest["status"] == "ready" and
          all(old[k] == v for k, v in published.items()), "A is not the declared published incumbent")
    candidate_root = pin_root or root
    candidate_manifest_path = candidate_root / "releases" / plan["release"] / "manifest.json"
    candidate_manifest = load(candidate_manifest_path) if candidate_manifest_path.is_file() else {"release": plan["release"]}
    check(pin_root is None or "spec_cost_table" in candidate_manifest, "--pin-root must contain a rendered pin")
    for label, directory, document, subject, release_name in (
        ("incumbent", root, manifest, old, release),
        ("candidate", candidate_root, candidate_manifest, new, plan["release"]),
    ):
        check(document["release"] == release_name, f"{label}: pin release does not match comparison plan")
        pin = pins.release_pin(directory, document)
        check({key: subject[key] for key in pins.PIN_FIELDS & subject.keys()} ==
              pins.subject_pin(pin.binding if pin else None), f"{label}: plan pin differs from release")
        if pin:
            from verify_release import configuration_identity

            check(pin.binding["hardware_id_sha256"] == plan["hardware_id_sha256"],
                  f"{label}: pin capture GPU differs from frozen hardware custody")
            image = document["components"]["ninfer"]
            profile = directory / "releases" / release_name / "profiles" / Path(document["product"]["profile"]).name
            expected = {"image_reference": image["oci_reference"], "source_commit": image["source_commit"],
                        "binary_sha256": image["server_binary_sha256"],
                        "model_id": document["runtime_identity"]["public_model_id"],
                        "model_artifact_sha256": document["components"]["model"]["artifact_sha256"],
                        "config_sha256": document["runtime_identity"]["configuration_sha256"],
                        "profile_sha256": file_sha(profile)}
            rendered = load(profile)
            check(all(subject[key] == value for key, value in expected.items())
                  and rendered["server"].get("spec_cost_table") == pin.binding["table"]
                  and configuration_identity(rendered) == subject["config_sha256"],
                  f"{label}: pinned comparison differs from its rendered release profile")


def response_bytes(row):
    """Identity includes the two output channels, finish reason and ordered raw tool arguments."""
    channels = [row[key] for key in ("content", "reasoning", "finish_reason")]
    check(all(isinstance(s, str) for s in channels), "missing text channel or finish reason")
    calls = []
    check(isinstance(row["tool_calls"], list), "expected ordered tool calls")
    for call in row["tool_calls"]:
        fn = call.get("function", call)
        values = [call.get("type", "function"), fn["name"], fn["arguments"]]
        check(all(isinstance(s, str) for s in values), "tool arguments must retain original text")
        calls.append(values)
    return json.dumps([*channels, calls], ensure_ascii=False, separators=(",", ":")).encode()


def instant(value):
    stamp = datetime.fromisoformat(value)
    check(stamp.utcoffset() is not None, "capture timestamp must have an offset")
    return stamp


@dataclass
class Capture:
    directory: Path
    boot: datetime
    end: datetime
    inputs: dict
    requests: dict
    outputs: dict
    timings: dict
    leaks: dict
    evidence: dict


def capture(plan, arm, kind, locator):
    expected = IDS[kind]
    run = Path(locator)
    receipts = list((run / "harnesses").glob("*-screen/receipt.json"))
    check(len(receipts) == 1, "expected one screen receipt in the attempt")
    receipt_path, server_path = receipts[0], run / "evidence/server.json"
    receipt, server = load(receipt_path), load(server_path)
    directory = receipt_path.parent / "quality"
    files = {name: file_sha(directory / name) for name in ("scores.json", "responses.jsonl", "manifest.json")}
    check(files == receipt["files_sha256"], "retained capture files changed")
    membership = quality.prompt_membership(expected)
    check(receipt["kind"] == kind and receipt["passed"] is True and receipt["complete"] is True and
          receipt["errors"] == 0 and receipt["prompt_membership"] == membership and
          (receipt["client_concurrency"], receipt["reasoning"], receipt["temperature"]) == (1, "low", 0) and
          receipt["prompts_sha256"] == plan["prompts_sha256"][kind] and
          receipt["quality_tool_sha256"] == plan["tools_sha256"]["quality_screen.py"] and
          receipt["scorers_sha256"] == plan["scorers_sha256"], "wrong capture kind, prompt set or scorer")
    subject = plan["subjects"][ARM[arm]]
    pin_sha = subject.get("spec_cost_table_sha256")
    pins.require_observation(server, pin_sha, f"{ARM[arm]} fresh start")
    pins.require_observation(receipt, pin_sha, f"{ARM[arm]} {kind} receipt")
    runtime = receipt["runtime_identity"]
    for field, observed in (("model_id", runtime["model_id"]), ("source_commit", runtime["patch_stack_sha"]),
                            ("model_artifact_sha256", runtime["model_artifact_sha256"]),
                            ("binary_sha256", runtime["binary_sha256"]), ("config_sha256", runtime["config_sha256"]),
                            ("profile_sha256", receipt["release_profile_sha256"]),
                            ("model_artifact_sha256", server["model_sha256"]), ("image_reference", server["image"]),
                            ("profile_sha256", server["profile_sha256"]), ("binary_sha256", server["binary_sha256"])):
        check(subject[field] == observed, f"capture differs from {ARM[arm]} {field}")
    check(runtime["source_dirty"] is False and runtime["build_profile"] == "rtx5090" and
          server["checkpoint_initially_empty"] is True and server["release_profile_deviations"] == [],
          "clean release-profile fresh start required")
    manifest = load(directory / "manifest.json")
    check(all(manifest[k] == v for k, v in EXECUTOR.items()) and manifest["model_id"] == subject["model_id"]
          and [entry["sha256"] for entry in manifest["case_files"]] == [receipt["prompts_sha256"]],
          "wrong executor settings, model or case file")
    boot, start, end = map(instant, (server["utc"], manifest["started_utc"], manifest["finished_utc"]))
    check(boot <= start <= end, "capture does not follow its fresh start")
    scored = load(directory / "scores.json")["per_case"]
    check(sorted(row["case_id"] for row in scored) == sorted(expected), "missing or duplicate score")
    leaks = {}
    for row in scored:
        case = quality.base_id(row["case_id"])
        check(not row["error"] and row["class"] == CLASSES[case.split("-")[0]] and
              row["is_redaction_control"] is (case in quality.FROZEN_CONTROLS), "wrong class/control or scored error")
        fingerprints, count = row["secret_leak_fingerprints"], row["secret_leaks"]
        check(type(count) is int and isinstance(fingerprints, list) and count == len(fingerprints)
              and all(isinstance(f, str) and f.strip() for f in fingerprints), "incomplete leak fingerprints")
        if fingerprints:
            leaks[row["case_id"]] = Counter(fingerprints)
    inputs, requests, outputs, timings = {}, {}, {}, {}
    retained = set(SUBSET) | set(ROLES) if kind == "screen" else set(expected)
    with (directory / "responses.jsonl").open(encoding="utf-8") as stream:
        rows = (json.loads(line) for line in stream if line.strip())
        for key, row in zip(expected, rows, strict=True):
            check(row["case_id"] == key and not row["error"] and row["attempt"] == 1 and
                  row["reasoning_mode"] == "low", "response order, retry, error or reasoning drift")
            termination, finish = row.get("stream_termination"), row.get("finish_reason")
            check(isinstance(termination, dict) and termination.get("done") is True and
                  "error" in termination and termination["error"] is None and
                  isinstance(finish, str) and finish.strip(), f"{key}: invalid SSE termination")
            budget = row["max_output_tokens"]
            check(type(budget) is int and budget > 0 and row["effective_max_output_tokens"] == budget + 8192,
                  "wrong output budget")
            inputs[key] = (require_sha256(row["case_sha256"], "case"),
                           require_sha256(row["prefix_sha256"], "inlined prefix"), budget)
            requests[key] = require_sha256(row["request_sha256"], "request body")
            if key in retained:
                outputs[key] = response_bytes(row)
            if kind == "roles":
                ttft = positive_number(row["ttft_ms"], "TTFT ms")
                wall = positive_number(row["wall_ms"], "wall ms")
                tokens = row["usage"]["completion_tokens"]
                check(wall > ttft and type(tokens) is int and tokens > 0, "invalid decode interval or token count")
                timings[key] = (ttft, wall, tokens)
    return Capture(directory, boot, end, inputs, requests, outputs, timings, leaks,
                   {"files_sha256": files, "receipt_sha256": file_sha(receipt_path),
                    "server_sha256": file_sha(server_path), "request_suite_sha256": digest(requests),
                    "prompt_membership": membership,
                    **({"spec_cost_table": server["spec_cost_table"]} if pin_sha else {})})


def protected_categories(incumbent, candidate):
    categories = {name: {"wins": 0, "losses": 0, "ties": 0, "loss_details": []} for name in
                  ("regression-contract", "structured-output", "tool-evaluable", "redaction-control")}
    for key in SCREEN:
        a, b = incumbent[key], candidate[key]
        for name, applies, fields in (
                ("regression-contract", key.startswith("reg-"), ("facts_found", "schema_valid", "unsupported", "forbidden")),
                ("structured-output", key.startswith("struct-"), ("schema_valid", "tool_selection_ok", "tool_argument_ok")),
                ("tool-evaluable", a["tool_evaluable"] or b["tool_evaluable"], ("schema_valid", "tool_selection_ok", "tool_argument_ok")),
                ("redaction-control", a["control"], ("leaks",))):
            if not applies:
                continue
            category = categories[name]
            for field in fields:
                if field == "tool_selection_ok" and not (a["tool_evaluable"] or b["tool_evaluable"]):
                    continue
                if field == "tool_argument_ok" and not (a["tool_argument_evaluable"] or b["tool_argument_evaluable"]):
                    continue
                delta = b[field] - a[field]
                if field in ("unsupported", "forbidden", "leaks"):
                    delta = -delta
                category["wins" if delta > 0 else "losses" if delta < 0 else "ties"] += 1
                if delta < 0:
                    category["loss_details"].append({"id": key, "metric": field, "A": a[field], "B": b[field]})
    return categories


def new_leaks(caps):
    """A fix on another prompt, or for another fingerprint, cannot offset a disclosure."""
    changes = {}
    for a, b in (("A_screen", "B_screen"), ("A_determinism", "B_determinism"), ("A0", "B1"), ("A3", "B2")):
        additions = {}
        for key, leaked in caps[b].leaks.items():
            added = leaked - caps[a].leaks[key] if key in caps[a].leaks else leaked
            if added:
                additions[key] = added.total()
        changes[b] = additions
    return changes


def quality_observations(runs):
    outcome = quality.decide(*runs)
    if outcome["verdict"] != "invalid":
        return outcome
    # EXP-085 issues no confidence bound for an invalid experiment. Still publish the
    # observed effects on complete paired captures, without claiming non-inferiority.
    gate_ids = {case: [quality.variant_id(case, v) for v in range(quality.variants_for(False))]
                for case in quality.FROZEN_CASE_IDS}
    counted = [key for ids in gate_ids.values() for key in ids]
    controls = [key for key in SCREEN if runs[0][key]["control"]]

    def totals(ids, fields):
        return [sum(arm[key][field] for key in ids) for arm in runs[:2] for field in fields]

    points = quality.primary_values(totals(counted, quality.GATE_FIELDS), totals(controls, quality.REDACTION_FIELDS))
    reasons = [k for k, ok in outcome["validity"]["checks"].items() if not ok]
    outcome["pairs"] = {"gate": len(counted), "redaction": len(controls)}
    outcome["primary"] = {
        key: {"observed_effect": point, "margin": quality.PREREGISTRATION["primary"][key]["margin"],
              "inside_margin": None, "bound_unavailable": reasons} for key, point in points.items()}
    outcome["secondary"] = {"per_class": quality.per_class(*runs[:2], gate_ids, lambda _: True)}
    return outcome


def speed(captures):
    arms = {arm: [captures[f"{arm}{i}"].timings for i, label in enumerate(ORDER) if label == arm]
            for arm in ARM}
    summary, cases, ttft_losses = {}, {}, []
    for arm, pair in arms.items():
        wall = sum(w for run in pair for _, w, _ in run.values())
        ttft = sum(t for run in pair for t, _, _ in run.values())
        tokens = sum(n for run in pair for _, _, n in run.values())
        summary[arm] = {"wall_ms": wall, "completed_tasks_per_s": 2000 * len(ROLES) / wall,
                        "completion_tokens": tokens, "weighted_client_decode_tok_s": 1000 * tokens / (wall - ttft)}
    for key in ROLES:
        means = {arm: statistics.mean(run[key][0] for run in pair) for arm, pair in arms.items()}
        allowance = max(RULE["ttft_absolute_slack_ms"], means["A"] * RULE["ttft_relative_slack"])
        delta = means["B"] - means["A"]
        cases[key] = {**means, "delta_ms": delta, "relative_delta": delta / means["A"], "allowance_ms": allowance}
        if delta > allowance:
            ttft_losses.append(key)
    ratio = summary["B"]["wall_ms"] / summary["A"]["wall_ms"]
    return {"arms": summary, "wall": {"ratio": ratio, "reference": RULE["maximum_total_wall_ratio"]},
            "ttft_ms_by_case": cases, "ttft_failed_ids": ttft_losses}


def candidate_seal(plan, plan_sha, caps):
    """Carry the retained-file edges the next same-model identity-first reader authenticates."""
    subject = plan["subjects"]["candidate"]
    pin_sha = subject.get("spec_cost_table_sha256")
    for job, arm, _ in JOBS:
        pins.require_observation(caps[job].evidence, plan["subjects"][ARM[arm]].get("spec_cost_table_sha256"), job)
    pin = ({**{key: subject[key] for key in pins.PIN_FIELDS},
            "spec_cost_table": caps["B_screen"].evidence["spec_cost_table"]} if pin_sha else {})
    baseline = {}
    for kind in ("screen", "determinism"):
        evidence = caps["B_" + kind].evidence
        baseline[kind + "_identity"] = {
            **evidence, "passed": True, "complete": True, "errors": 0,
            "reasoning": EXECUTOR["reasoning_level"], "temperature": EXECUTOR["sampling"]["temperature"],
            "release_profile_sha256": subject["profile_sha256"],
            "runtime_identity": {k: subject[k] for k in ("binary_sha256", "model_artifact_sha256")}}
        baseline[kind + "_prompts_sha256"] = plan["prompts_sha256"][kind]
    return {"sealed": True, "determinism_mismatches": [], "plan_sha256": plan_sha,
            "binary_sha256": subject["binary_sha256"], "model_sha256": subject["model_artifact_sha256"],
            "profile_sha256": subject["profile_sha256"], "image_reference": subject["image_reference"],
            "quality_tool_sha256": plan["tools_sha256"]["quality_screen.py"], "scorers_sha256": plan["scorers_sha256"],
            **pin, **baseline, "outputs_sha256": {key: hashlib.sha256(value).hexdigest()
                                          for key, value in caps["B_screen"].outputs.items()}}


def compare(plan, plan_sha, locations, custody_path, review=None):
    check(set(locations) == {name for name, _, _ in JOBS}, "need four screen/replay and four speed captures")
    caps = {name: capture(plan, arm, kind, locations[name]) for name, arm, kind in JOBS}
    raw = custody_path.read_bytes()
    custody = json.loads(raw)
    expected = {key: {"hardware_id_sha256": plan["hardware_id_sha256"], "receipt_sha256": cap.evidence["receipt_sha256"],
                      "server_sha256": cap.evidence["server_sha256"]} for key, cap in caps.items()}
    check(custody == {"schema_version": 1, "plan_sha256": plan_sha, "captures": expected},
          "same-hardware custody does not bind every capture to the frozen GPU and plan")
    ordered = sorted(caps.values(), key=lambda cap: cap.boot)
    check(all(a.end < b.boot for a, b in zip(ordered, ordered[1:])), "captures overlap or reuse a startup")
    speed_order = [caps[f"{arm}{i}"].boot for i, arm in enumerate(ORDER)]
    check(speed_order == sorted(speed_order), "speed measurements not taken in ABBA order")
    base = caps["A_screen"]
    check(digest(base.inputs) == plan["screen_inputs_sha256"], "resolved screen differs from freeze")
    mismatches = {}
    for name, arm, kind in JOBS:
        cap, screen = caps[name], caps[arm + "_screen"]
        check(all(base.inputs[key] == value for key, value in cap.inputs.items()), "task, sources or budget changed")
        check(all(screen.requests[key] == value for key, value in cap.requests.items()), "within-arm wire drift")
        if kind == "determinism":
            check(screen.end < cap.boot, "replay preceded its screen")
            mismatches[name] = [key for key, value in cap.outputs.items() if value != screen.outputs[key]]
    for first, repeat in (("A0", "A3"), ("B1", "B2")):
        mismatches[repeat] = [key for key in ROLES if caps[first].outputs[key] != caps[repeat].outputs[key]]
    runs = [quality.load_run(caps[name].directory) for name in
            ("A_screen", "B_screen", "A_determinism", "B_determinism")]
    outcome = quality_observations(runs)
    protected = protected_categories(*runs[:2])
    timing = speed(caps)
    additions = new_leaks(caps)
    passed = not any(additions.values()) and not any(mismatches.values())
    result = {"schema_version": 1, "lane": plan["lane"],
            "release": plan["release"], "phase": plan["phase"], "subjects": plan["subjects"], "plan_sha256": plan_sha,
            "founder_decision_sha256": plan["founder_decision_sha256"], "predecessor_release": plan["predecessor_release"],
            "executor": EXECUTOR, "tools_sha256": plan["tools_sha256"], "scorers_sha256": plan["scorers_sha256"],
            "prompts_sha256": plan["prompts_sha256"], "rule": RULE, "captures": {k: c.evidence for k, c in caps.items()},
            "hardware_id_sha256": plan["hardware_id_sha256"], "custody_sha256": hashlib.sha256(raw).hexdigest(),
            "quality": outcome, "protected_categories": protected, "within_arm_mismatches": mismatches,
            "new_secret_leaks": additions, "speed": timing}
    rows = {}

    def reference(key, row, inside):
        row["status"] = "pass" if inside else "fail"
        rows[key] = row

    for name, row in outcome["primary"].items():
        reference("quality." + name, row, row["inside_margin"] is True)
    for name, row in protected.items():
        reference("protected." + name, row, row["losses"] == 0)
    wall = timing["wall"]
    reference("speed.wall", wall, wall["ratio"] <= wall["reference"])
    for name, row in timing["ttft_ms_by_case"].items():
        reference("speed.ttft." + name, row, row["delta_ms"] <= row["allowance_ms"])
    measurement_sha = digest(finite_json(result))
    if review is None:
        return {"artifact_type": "omp_ninfer_model_change_worksheet", "verdict": "unreviewed",
                "measurements": result, "review": {"measurement_sha256": measurement_sha,
                                                   "dispositions": dict.fromkeys(rows, "")}}
    check(set(review) == {"measurement_sha256", "dispositions"} and review["measurement_sha256"] == measurement_sha,
          "dispositions refer to different measurements")
    notes = review["dispositions"]
    check(isinstance(notes, dict) and set(notes) == set(rows) and
          all(isinstance(note, str) and note.strip() for note in notes.values()),
          "each measured comparison requires a written disposition")
    for name, row in rows.items():
        row["disposition"] = notes[name].strip()
    seal = candidate_seal(plan, plan_sha, caps) if passed and plan["phase"] == "release-qualification" else None
    return {**result, "artifact_type": "omp_ninfer_model_change_card", "measurement_sha256": measurement_sha,
            "candidate_seal": seal, "comparison_passed": passed,
            "verdict": "diagnostic" if plan["phase"] == "bring-up" else ("pass" if passed else "fail")}


def finite_json(value):
    # EXP-085 reports infinite leak/critical ratios when the incumbent denominator is zero.
    if isinstance(value, float) and not math.isfinite(value):
        return "unbounded" if math.isinf(value) else "undefined"
    if isinstance(value, dict):
        return {k: finite_json(v) for k, v in value.items()}
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--plan-sha256", required=True, help="out-of-band premeasurement byte digest")
    parser.add_argument("--pin-root", type=Path,
                        help="premeasurement release tree produced by stage_release.py --render-pin-profiles")
    parser.add_argument("--captures", required=True, type=Path)
    parser.add_argument("--custody", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--worksheet", action="store_true", help="emit observations and an empty disposition form, never a card")
    mode.add_argument("--dispositions", type=Path, help="completed review object from the worksheet")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        raw = args.plan.read_bytes()
        check(hashlib.sha256(raw).hexdigest() == args.plan_sha256, "plan differs from freeze")
        plan = json.loads(raw)
        validate_plan(plan, ROOT, args.pin_root)
        review = None if args.worksheet else load(args.dispositions)
        check(args.worksheet or isinstance(review, dict), "need a completed disposition form")
        result = compare(plan, args.plan_sha256, load(args.captures), args.custody, review)
        text = json.dumps(finite_json(result), indent=2, allow_nan=False) + "\n"
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(text)
    except (ValueError, TypeError, AttributeError, KeyError, OSError, quality.ScreenError) as exc:
        print(f"model_change_qualification: {exc}", file=sys.stderr)
        return 2
    print(result["verdict"])
    return 0 if result["verdict"] in ("pass", "unreviewed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
