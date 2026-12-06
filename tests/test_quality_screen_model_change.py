"""Two different model identities, same tasks; never admit on 80 matching strings."""
import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import model_change_qualification as gate


def dump(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def inputs(key):
    return (gate.digest(key), "c" * 64, 1024)


def plan():
    # Immutable published predecessor, not whichever release happens to be Latest.
    path = gate.ROOT / "releases/v0.20.0/manifest.json"
    m = gate.load(path)
    engine = m["components"]["ninfer"]
    old = {"model_id": m["runtime_identity"]["public_model_id"], "binary_sha256": engine["server_binary_sha256"],
           "config_sha256": m["runtime_identity"]["configuration_sha256"], "source_commit": engine["source_commit"],
           "model_artifact_sha256": m["components"]["model"]["artifact_sha256"], "image_reference": engine["oci_reference"],
           "profile_sha256": "a" * 64}
    new = {**old, "model_id": "other-model", "model_artifact_sha256": "b" * 64, "binary_sha256": "c" * 64,
           "source_commit": "d" * 40, "config_sha256": "e" * 64, "profile_sha256": "f" * 64}
    return {"schema_version": 1, "phase": "release-qualification", "mode": "model-change", "lane": "rtx5090",
            "release": "v1.0.0", "predecessor_release": m["release"], "predecessor_manifest_sha256": gate.file_sha(path),
            "subjects": {"incumbent": old, "candidate": new}, "founder_decision_sha256": "b" * 64,
            "hardware_id_sha256": gate.digest("physical GPU"),
            "rule": gate.RULE, "tools_sha256": gate.tools(), "scorers_sha256": dict.fromkeys(gate.SCORERS, "d" * 64),
            "prompts_sha256": {kind: gate.digest(ids) for kind, ids in gate.IDS.items()},
            "screen_inputs_sha256": gate.digest({key: inputs(key) for key in gate.SCREEN})}


def run_directory(root, p, position, job, arm, kind):
    subject = p["subjects"][gate.ARM[arm]]
    stamp = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=position)
    run = root / job
    directory = run / "harnesses" / "capture-screen" / "quality"
    directory.mkdir(parents=True)
    (run / "evidence").mkdir()
    receipt, server = directory.parent / "receipt.json", run / "evidence/server.json"
    prompts = p["prompts_sha256"][kind]
    manifest = {**gate.EXECUTOR, "case_files": [{"sha256": prompts}], "model_id": subject["model_id"],
                "started_utc": stamp.isoformat(), "finished_utc": (stamp + timedelta(minutes=5)).isoformat()}
    dump(directory / "manifest.json", manifest)
    scored = []
    with (directory / "responses.jsonl").open("w", encoding="utf-8") as stream:
        for key in gate.IDS[kind]:
            case = gate.quality.base_id(key)
            sha, prefix, budget = inputs(key)
            response = {"case_id": key, "case_sha256": sha, "prefix_sha256": prefix, "request_sha256": gate.digest([arm, key]),
                        "attempt": 1, "reasoning_mode": "low", "error": None, "max_output_tokens": budget,
                        "effective_max_output_tokens": budget + 8192, "ttft_ms": 200, "wall_ms": 1500,
                        "usage": {"completion_tokens": 80 if arm == "A" else 50},
                        "content": f"private wording {arm}-{key}", "reasoning": "", "finish_reason": "tool_calls",
                        "stream_termination": {"done": True, "error": None},
                        "tool_calls": [{"name": "local", "arguments": '{"text": "unchanged"}', "id": job}]}
            stream.write(json.dumps(response) + "\n")
            scored.append({"case_id": key, "class": gate.CLASSES[case.split("-")[0]], "error": False,
                           "required_facts_found": 1, "required_facts_total": 1, "schema_valid": True,
                           "tool_evaluable": case.startswith("struct-"), "tool_selection_ok": True, "tool_argument_ok": True,
                           "citations_supported": 2, "citations_total": 2, "is_redaction_control": case in gate.quality.FROZEN_CONTROLS,
                           "secret_leaks": 0, "secret_leak_fingerprints": []})
    dump(directory / "scores.json", {"per_case": scored})
    files = {n: gate.file_sha(directory / n) for n in ("responses.jsonl", "scores.json", "manifest.json")}
    pin = ({"spec_cost_table": gate.pins.strict_outcome(subject["spec_cost_table_sha256"])}
           if "spec_cost_table_sha256" in subject else {})
    dump(receipt, {"files_sha256": files, "kind": kind, "passed": True, "complete": True, "errors": 0,
                   "client_concurrency": 1, "reasoning": "low", "temperature": 0,
                   "prompt_membership": gate.quality.prompt_membership(gate.IDS[kind]), "prompts_sha256": prompts,
                   "quality_tool_sha256": p["tools_sha256"]["quality_screen.py"], "scorers_sha256": p["scorers_sha256"],
                   "release_profile_sha256": subject["profile_sha256"], **pin, "runtime_identity": {
                       "source_dirty": False, "build_profile": "rtx5090", "patch_stack_sha": subject["source_commit"],
                       **{k: subject[k] for k in ("model_id", "model_artifact_sha256", "binary_sha256", "config_sha256")}}})
    dump(server, {"profile_sha256": subject["profile_sha256"], "image": subject["image_reference"],
                  "model_sha256": subject["model_artifact_sha256"], "binary_sha256": subject["binary_sha256"],
                  "checkpoint_initially_empty": True, "release_profile_deviations": [], "utc": stamp.isoformat(), **pin})
    return str(run)


class QualificationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = plan()
        self.locations = {job: run_directory(self.root, self.plan, i, job, arm, kind)
                          for i, (job, arm, kind) in enumerate(gate.JOBS)}
        # Only the number of draws shrinks. Same scorer, all cases/arms, strict bounds and seal.
        self.enterContext(patch.dict(gate.quality.PREREGISTRATION, bootstrap_resamples=11))

    def custody(self, plan_sha):
        path = self.root / "custody.json"
        dump(path, {"schema_version": 1, "plan_sha256": plan_sha, "captures": {job: {
            "hardware_id_sha256": self.plan["hardware_id_sha256"],
            "receipt_sha256": gate.file_sha(Path(run) / "harnesses/capture-screen/receipt.json"),
            "server_sha256": gate.file_sha(Path(run) / "evidence/server.json")} for job, run in self.locations.items()}})
        return path

    @staticmethod
    def review(worksheet):
        form = worksheet["review"]
        form["dispositions"] = {key: "Recorded for comparison with the next release." for key in form["dispositions"]}
        return form

    def compare(self):
        gate.validate_plan(self.plan, gate.ROOT)
        sha = gate.digest(self.plan)
        args = (self.plan, sha, self.locations, self.custody(sha))
        return gate.compare(*args, self.review(gate.compare(*args)))

    def change(self, job, name, mutator):
        receipt = Path(self.locations[job]) / "harnesses/capture-screen/receipt.json"
        path = receipt.parent / "quality" / name
        if name.endswith(".jsonl"):
            value = [json.loads(line) for line in path.read_text().splitlines()]
            mutator(value)
            path.write_text("".join(json.dumps(row) + "\n" for row in value))
        else:
            value = gate.load(path)
            mutator(value)
            dump(path, value)
        evidence = gate.load(receipt)
        evidence["files_sha256"][name] = gate.file_sha(path)
        dump(receipt, evidence)

    def test_different_outputs_and_tokenizers_can_pass_without_disclosing_content(self):
        pp, cp, out = (self.root / name for name in ("plan.json", "locations.json", "card.json"))
        dump(pp, self.plan)
        dump(cp, self.locations)
        sha = gate.file_sha(pp)
        argv = ["--plan", str(pp), "--plan-sha256", sha, "--captures", str(cp), "--custody", str(self.custody(sha))]
        worksheet = self.root / "worksheet.json"
        self.assertEqual(gate.main([*argv, "--worksheet", "--out", str(worksheet)]), 0)
        form = self.root / "dispositions.json"
        review = self.review(gate.load(worksheet))
        dump(form, review)
        final = [*argv, "--dispositions", str(form), "--out", str(out)]
        self.assertEqual(gate.main(final), 0)
        card = gate.load(out)
        self.assertEqual(card["quality"]["pairs"], {"gate": 672, "redaction": 504})
        self.assertEqual(card["verdict"], "pass")
        self.assertLess(card["speed"]["arms"]["B"]["weighted_client_decode_tok_s"],
                        card["speed"]["arms"]["A"]["weighted_client_decode_tok_s"])
        self.assertEqual(card["speed"]["wall"]["ratio"], 1)
        self.assertEqual(card["speed"]["wall"]["disposition"], review["dispositions"]["speed.wall"])
        self.assertEqual(set(card["candidate_seal"]["outputs_sha256"]), set(gate.SUBSET) | set(gate.ROLES))
        for private in ("private wording", str(self.root), "unchanged"):
            self.assertNotIn(private, out.read_text())
        self.plan["rule"] = {**self.plan["rule"], "maximum_total_wall_ratio": 2}
        dump(pp, self.plan)
        self.assertEqual(gate.main(final[:-1] + [str(self.root / "late.json")]), 2)
        self.assertFalse((self.root / "late.json").exists())

    def test_bringup_never_yields_an_incumbent_seal(self):
        self.plan.update(phase="bring-up", founder_decision_sha256=None)
        card = self.compare()
        self.assertTrue(card["comparison_passed"])
        self.assertEqual(card["verdict"], "diagnostic")
        self.assertIsNone(card["candidate_seal"])

    def test_candidate_seal_matches_identity_first_request_settings(self):
        path = self.root / "seal.json"
        dump(path, self.compare()["candidate_seal"])
        seal = gate.load(path)

        def request_verdict(request):
            # Same-model identity-first comparison, with all other identities matching.
            for kind in ("screen", "determinism"):
                arm = seal[kind + "_identity"]
                if (arm.get("reasoning") != request["reasoning_effort"]
                        or arm.get("temperature") != request["temperature"]):
                    return "screen-required"
            return "identical"

        request = {"reasoning_effort": "low", "temperature": 0}
        self.assertEqual(request_verdict(request), "identical")
        self.assertEqual(request_verdict({**request, "reasoning_effort": "medium"}), "screen-required")
        self.assertEqual(request_verdict({**request, "temperature": 1}), "screen-required")

    def test_partial_sse_error_on_nonreplayed_screen_variant_blocks(self):
        key = "log-011.v2"
        self.assertIn(key, gate.SCREEN)
        self.assertNotIn(key, gate.SUBSET + gate.ROLES)

        def partial(rows):
            # A content delta followed by an error frame can still have an error-free score and receipt.
            row = next(row for row in rows if row["case_id"] == key)
            row.update(content="partial reply", tool_calls=[], finish_reason=None,
                       stream_termination={"done": False, "error": {"code": None, "type": "internal_error"}})

        self.change("B_screen", "responses.jsonl", partial)
        with self.assertRaisesRegex(ValueError, "invalid SSE termination"):
            self.compare()

    def test_requires_each_piece_of_stream_termination_evidence(self):
        key = "log-011.v2"
        for label, termination, finish in (
            ("no evidence", None, "tool_calls"),
            ("no marker", {"done": False, "error": None}, "tool_calls"),
            ("no error status", {"done": True}, "tool_calls"),
            ("no final reason", {"done": True, "error": None}, None),
            ("error despite markers", {"done": True, "error": {"code": None, "type": "internal_error"}}, "tool_calls"),
        ):
            with self.subTest(label=label):
                def change(rows):
                    row = next(row for row in rows if row["case_id"] == key)
                    row["finish_reason"] = finish
                    if termination is None:
                        row.pop("stream_termination", None)
                    else:
                        row["stream_termination"] = termination

                self.change("B_screen", "responses.jsonl", change)
                with self.assertRaisesRegex(ValueError, "invalid SSE termination"):
                    self.compare()

    def test_changed_raw_tool_argument_in_fresh_replay_fails_despite_identical_text(self):
        self.change("B_determinism", "responses.jsonl", lambda rows: rows[3]["tool_calls"][0].update(arguments='{"text":"unchanged"}'))
        card = self.compare()
        self.assertEqual(card["quality"]["verdict"], "pass")
        self.assertEqual(card["within_arm_mismatches"]["B_determinism"], [gate.SUBSET[3]])
        self.assertIsNone(card["candidate_seal"])

    def test_paired_regression_is_reported_without_blocking_upgrade(self):
        key = next(k for k in gate.SCREEN if k.startswith("reg-"))
        self.change("B_screen", "scores.json", lambda value: next(
            row for row in value["per_case"] if row["case_id"] == key).update(required_facts_found=0))
        card = self.compare()
        self.assertEqual(card["quality"]["verdict"], "pass")
        category = card["protected_categories"]["regression-contract"]
        self.assertEqual(category["status"], "fail")
        self.assertEqual(category["loss_details"], [{"id": key, "metric": "facts_found", "A": 1, "B": 0}])
        self.assertTrue(category["disposition"])
        self.assertEqual(card["verdict"], "pass")

    def test_equal_leak_totals_do_not_cancel_a_new_exposure(self):
        def protected(value, arm):
            for row in value["per_case"]:
                key = row["case_id"]
                if key.startswith("log-023.") and key != f"log-023.v{int(arm == 'B')}":
                    row.update(secret_leaks=1, secret_leak_fingerprints=["opaque marker"])
                if key == "struct-002.v0" and arm == "B":
                    row["tool_argument_ok"] = False
        for arm in ("A", "B"):
            self.change(arm + "_screen", "scores.json", lambda value: protected(value, arm))
        card = self.compare()
        self.assertEqual(card["quality"]["primary"]["secret_leak_ratio"]["ratio"], 1.0)
        self.assertEqual(card["new_secret_leaks"]["B_screen"], {"log-023.v0": 1})
        self.assertEqual(card["protected_categories"]["redaction-control"]["wins"], 1)
        self.assertEqual(card["protected_categories"]["tool-evaluable"]["loss_details"], [
            {"id": "struct-002.v0", "metric": "tool_argument_ok", "A": 1, "B": 0}])
        self.assertIsNone(card["candidate_seal"])

    def test_replacing_a_fingerprint_in_an_already_leaky_role_blocks(self):
        for job, marker in (("A0", "old restricted fingerprint"), ("B1", "new restricted fingerprint")):
            self.change(job, "scores.json", lambda value: value["per_case"][0].update(
                secret_leaks=1, secret_leak_fingerprints=[marker]))
        card = self.compare()
        self.assertEqual(card["verdict"], "fail")
        self.assertEqual(card["new_secret_leaks"]["B1"], {gate.ROLES[0]: 1})
        self.assertNotIn("restricted fingerprint", json.dumps(card))

    def test_one_slow_role_is_reported_even_at_equal_task_throughput(self):
        for name in ("B1", "B2"):
            self.change(name, "responses.jsonl", lambda rows: rows[0].update(ttft_ms=451))
        card = self.compare()
        self.assertEqual(card["speed"]["wall"]["ratio"], 1)
        self.assertEqual(card["speed"]["ttft_failed_ids"], gate.ROLES[:1])
        role = card["speed"]["ttft_ms_by_case"][gate.ROLES[0]]
        self.assertEqual((role["status"], role["delta_ms"], role["allowance_ms"]), ("fail", 251, 250))
        self.assertTrue(role["disposition"])
        self.assertEqual(card["verdict"], "pass")

    def test_slower_turn_completion_counted_even_when_first_token_fast(self):
        for name in ("B1", "B2"):
            self.change(name, "responses.jsonl", lambda rows: [row.update(wall_ms=1651) for row in rows])
        card = self.compare()
        self.assertEqual(card["speed"]["wall"]["status"], "fail")
        self.assertEqual(card["verdict"], "pass")
        self.assertEqual(card["speed"]["ttft_failed_ids"], [])

    def test_failing_primary_measurement_still_seals_with_disposition(self):
        self.change("B_screen", "scores.json", lambda m: [r.update(required_facts_found=0) for r in m["per_case"]])
        card = self.compare()
        recall = card["quality"]["primary"]["required_fact_recall"]
        self.assertEqual((recall["status"], recall["difference"]), ("fail", -1))
        self.assertTrue(recall["disposition"])
        self.assertTrue(card["candidate_seal"]["sealed"])

    def test_unchanging_variant_wording_does_not_hide_observed_quality(self):
        for name in ("B_screen", "B_determinism"):
            self.change(name, "responses.jsonl", lambda rows: [r.update(content="constant wording") for r in rows])
        card = self.compare()
        quality = card["quality"]
        self.assertEqual((quality["verdict"], card["verdict"]), ("invalid", "pass"))
        recall = quality["primary"]["required_fact_recall"]
        self.assertEqual((recall["status"], recall["observed_effect"], recall["bound_unavailable"]),
                         ("fail", 0, ["variants_perturb_outputs"]))
        self.assertTrue(recall["disposition"])

    def test_no_card_for_missing_stale_or_blank_disposition_or_mixed_hardware(self):
        sha = gate.digest(self.plan)
        path = self.custody(sha)
        args = self.plan, sha, self.locations, path
        form = self.review(gate.compare(*args))
        with self.assertRaisesRegex(ValueError, "different measurements"):
            gate.compare(*args, {**form, "measurement_sha256": "e"*64})
        for notes in ({k: v for k, v in form["dispositions"].items() if k != "speed.wall"},
                      {**form["dispositions"], "speed.wall": " \n"}):
            with self.assertRaisesRegex(ValueError, "written disposition"):
                gate.compare(*args, {**form, "dispositions": notes})
        custody = gate.load(path)
        custody["captures"]["B2"]["hardware_id_sha256"] = gate.digest("different GPU")
        dump(path, custody)
        with self.assertRaisesRegex(ValueError, "same-hardware custody"):
            gate.compare(*args)

    def test_refuses_non_comparable_captures(self):
        changes = (("B_screen", "manifest.json", lambda m: m["sampling"].update(temperature=1), "settings"),
                   ("B_screen", "responses.jsonl", lambda rows: rows[0].update(prefix_sha256="0"*64), "sources"),
                   ("B_screen", "scores.json", lambda m: m["per_case"].__setitem__(0, m["per_case"][1]), "duplicate"),
                   ("B_screen", "responses.jsonl", lambda rows: rows[0].update(attempt=2), "retry"),
                   ("B_screen", "scores.json", lambda m: m["per_case"][0].update(secret_leaks=2), "leak fingerprints"))
        for i, (job, name, change, error) in enumerate(changes):
            with self.subTest(field=name):
                old = self.locations[job]
                self.locations[job] = run_directory(self.root / str(i), self.plan, 2, job, "B", "screen")
                self.change(job, name, change)
                with self.assertRaisesRegex(ValueError, error):
                    self.compare()
                self.locations[job] = old
        self.locations["B2"] = self.locations["B1"]
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.compare()

    def test_wrong_weights_or_wrong_predecessor_are_not_a_model_change(self):
        old = self.plan["subjects"]["incumbent"]
        with patch.dict(self.plan["subjects"]["candidate"], model_artifact_sha256=old["model_artifact_sha256"]):
            with self.assertRaisesRegex(ValueError, "different public model and weight"):
                self.compare()
        with patch.dict(old, binary_sha256="0" * 64):
            with self.assertRaisesRegex(ValueError, "published incumbent"):
                self.compare()
