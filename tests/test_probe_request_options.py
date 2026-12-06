"""Capture the three probes' serialized requests and their option bindings."""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import http.server
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import concurrency_probe as concurrency
import engine_window_compare
from fleet_probe import IDENTITY_KEYS
import qualify_rtx5090_profile as profile
import speculative_decode_probe as speculative


STAMP = dt.datetime(2026, 1, 2, tzinfo=dt.UTC)
MODEL = "fixture-model"
KEY = 'fixture-api-key-"never-publish"'
MESSAGES = [{"role": "user", "content": "Find the résumé.\n\nTest document."}]
NONCE = "0123456789abcdef"
ANSWER = "ORCHID=493817; COLOR=COBALT"
FIXED_CLOCK = SimpleNamespace(UTC=dt.UTC, datetime=SimpleNamespace(now=lambda _: STAMP))


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class CaptureHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send_document(self, status, document, stream=False):
        if stream:
            events = (
                {"type": "response.output_text.delta", "delta": "ok"},
                {"type": "response.completed", "response": document},
            )
            body = "".join(f"data: {json.dumps(event)}\n\n" for event in events).encode()
        else:
            body = json.dumps(document).encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.gets.append(self.path)
        if self.path == "/v1/ninfer/status":
            self.send_document(200, {"artifact_type": "ninfer_server_status", "schema_version": 1,
                                     "status": "ok", "identity": self.server.runtime_identity,
                                     "runtime": self.server.runtime, "scheduler": {}, "cache": {}, "mtp": {}})
        else:
            self.send_document(200, {"status": "ok"})

    def do_DELETE(self):
        self.server.deleted.add(self.path.rsplit("/", 1)[-1])
        self.send_document(200, {"deleted": True})

    def do_POST(self):
        wire = self.rfile.read(int(self.headers["Content-Length"]))
        with self.server.capture_lock:
            self.server.posts.append((self.path, wire))
            response_id = f"response-{len(self.server.posts)}"
        payload = json.loads(wire)
        if self.path == "/v1/chat/completions":
            self.send_document(200, {"choices": [{"message": {"content": ANSWER}}],
                                     "usage": {"prompt_tokens": self.server.prefill_tokens, "completion_tokens": 1}})
        elif payload.get("previous_response_id") in self.server.deleted:
            self.send_document(404, {"error": {"code": "previous_response_not_found"}})
        else:
            self.send_document(200, {"id": response_id, "status": "completed",
                                     "usage": {"input_tokens": 16, "output_tokens": 1}}, payload.get("stream"))


class ProbeRequestOptionsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.key = root / "key"
        self.key.write_text(KEY, encoding="utf-8")
        self.fixture = root / "fixture.json"
        self.fixture.write_text(json.dumps(MESSAGES), encoding="utf-8")
        self.receipt = root / "receipt.json"

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), CaptureHandler)
        self.server.posts = []
        self.server.gets = []
        self.server.deleted = set()
        self.server.runtime_identity = {key: False if key == "source_dirty" else "fixture" for key in IDENTITY_KEYS}
        self.server.runtime = {}
        self.server.prefill_tokens = 16
        self.server.capture_lock = threading.Lock()
        worker = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def invoke(self, probe, *options, receipt_flag="--receipt", model=MODEL):
        argv = ["--base-url", f"http://127.0.0.1:{self.server.server_port}",
                "--api-key-file", str(self.key), "--model", model, receipt_flag, str(self.receipt)]
        if probe is not concurrency:
            argv.extend(("--long-fixture", str(self.fixture)))
        if probe is speculative:
            argv.extend(("--arm", "fixture", "--contexts", "0", "--continuation-context", "0", "--pair",
                         "--timeout", "5", "--log-cmd", "unused-by-capture"))
        if probe is concurrency:
            argv.extend(("--scenario", "solo", "--scenario", "fanout", "--fanout-base-tokens", "80", "--branches", "1",
                         "--timeout", "5"))
        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            if probe is profile:
                stack.enter_context(mock.patch.object(profile, "dt", FIXED_CLOCK))
                stack.enter_context(mock.patch.object(sys, "argv", ["profile", *argv, *options]))
                return probe.main()
            if probe is speculative:
                stack.enter_context(mock.patch.object(speculative.secrets, "token_hex", return_value=NONCE))
                stack.enter_context(mock.patch.object(speculative.time, "sleep"))
                stack.enter_context(mock.patch.object(speculative, "log_records", return_value=[]))
            else:
                stack.enter_context(mock.patch.object(engine_window_compare, "dt", FIXED_CLOCK))
            return probe.main([*argv, *options])

    def test_long_context_binds_prefill_usage_and_the_matching_runtime_wire_schema(self):
        model = "q4-ninfer"
        window = 524288
        target = window - 4096
        self.server.runtime_identity["model_id"] = model
        self.server.runtime = {"public_model_id": model, "max_context": window}
        self.server.prefill_tokens = target
        with contextlib.redirect_stderr(io.StringIO()) as stderr, self.assertRaises(SystemExit) as missing:
            self.invoke(profile, model=model)
        self.assertEqual(missing.exception.code, 2)
        self.assertIn("requires --log-cmd", stderr.getvalue())
        self.assertFalse(self.receipt.exists())

        def run_log(_cmd, _timeout):
            request = json.loads(self.server.posts[0][1])
            wire = {"artifact_type": "ninfer_serve_request_log", "server_instance_id": "server-fixture"}
            identity = self.server.runtime_identity if matching_identity else {
                **self.server.runtime_identity, "binary_sha256": "other-binary"}
            start = {**wire, "event": "server_start", "schema_version": startup_schema, "identity": identity}
            done = {**wire, "event": "request_done", "schema_version": terminal_schema,
                    "request": {"client_identity": {"request_sha256": request["ninfer_request_id"]}},
                    "result": {"prompt_tokens": self.server.prefill_tokens, "completion_tokens": 1,
                               "prefix_cache_hit_tokens": 0}}
            return "\n".join(map(json.dumps, (start, done)))

        for startup_schema, terminal_schema, matching_identity, prompt, error in (
            (35, 35, True, target, None),
            (34, 34, True, target, "observed 34"),
            (35, 34, True, target, "terminal log schema differs"),
            (35, 35, False, target, "matching the runtime identity"),
            (35, 35, True, 130048, None),
            (35, 35, True, target + 1, None),
        ):
            with self.subTest(schema=startup_schema, terminal=terminal_schema, identity=matching_identity, prompt=prompt):
                self.server.posts.clear()
                self.server.deleted.clear()
                self.server.prefill_tokens = prompt
                passed = error is None and prompt == target
                with mock.patch.object(profile, "run_cmd", side_effect=run_log):
                    self.assertEqual(self.invoke(profile, "--log-cmd", "request-log", model=model), 0 if passed else 1)
                receipt = json.loads(self.receipt.read_bytes())
                self.assertEqual(receipt["gates"]["prefill_curve"]["prompt_tokens"], prompt)
                if error is not None:
                    self.assertIn(error, receipt["log_join_error"])
                else:
                    self.assertEqual(receipt["request_log_schema_version"], 35)
                    self.assertEqual(receipt["gates"]["prefill_curve"]["context_size_passed"], passed)
        with mock.patch.object(profile, "run_cmd", return_value=""):
            self.assertEqual(self.invoke(profile, "--log-cmd", "empty-request-log", model=model), 1)
        self.assertNotIn("request_log_schema_version", json.loads(self.receipt.read_bytes()))

    def profile_requests(self):
        prefill = {"model": MODEL, "messages": MESSAGES, "max_completion_tokens": 128,
                   "temperature": 0, "reasoning_effort": "none"}
        session = sha(f"qualify-5090-decode-{STAMP.isoformat()}")
        decode = {"model": MODEL, "input": profile.DECODE_PROMPT, "store": False, "temperature": 0,
                  "max_output_tokens": 2048, "ninfer_session": session, "ninfer_request_id": sha(f"decode-{session}")}
        protocol = []
        for text, parent in (
            ("You are a build assistant. Reply with the single word READY.", None),
            ("Fork A: reply with the single word ALPHA.", "response-3"),
            ("Fork B: reply with the single word BRAVO.", "response-3"),
            ("Continue: reply with the single word CHARLIE.", "response-5"),
            ("Continue: reply with the single word CHARLIE.", "response-4"),
            ("Continue: reply with the single word CHARLIE.", "response-5"),
        ):
            body = {"model": MODEL, "input": text, "store": True, "temperature": 0,
                    "max_output_tokens": 16, "ninfer_session": sha(f"qualify-5090-protocol-{STAMP.isoformat()}")}
            if parent is not None:
                body["previous_response_id"] = parent
            protocol.append(("/v1/responses", body))
        return [("/v1/chat/completions", prefill), ("/v1/responses", decode), *protocol]

    def speculative_requests(self):
        initial = [{"role": "user", "content": f"Request {NONCE}.\n\n{speculative.INSTRUCTION}"}]
        continued = initial + [{"role": "assistant", "content": ANSWER},
                               {"role": "user", "content": speculative.CONTINUATION}]
        return [("/v1/chat/completions", {"model": MODEL, "messages": messages, "max_completion_tokens": limit,
                                        "temperature": 0, "reasoning_effort": "none"})
                for messages, limit in ((initial, 2048), (continued, 1024), (initial, 1024), (initial, 1024))]

    def concurrency_requests(self):
        requests = []
        for label, text, store, limit, session_label, parent in (
            ("solo", concurrency.DECODE_PROMPT, False, 1024, "solo", None),
            ("fanout-base", concurrency.long_input(80, "", fanout=True), True, 40, "fanout-base", None),
            ("branch-0", "Branch role 0: summarize entry 5 in six words.", True, 80, "fanout-base", "response-2"),
        ):
            session = sha(f"engine-window-{session_label}-{STAMP.isoformat()}")
            request_id = sha(f"engine-window-{label}-{STAMP.isoformat()}")
            body = {"model": MODEL, "input": text, "temperature": 0, "stream": True, "store": store,
                    "max_output_tokens": limit, "ninfer_session": session, "ninfer_request_id": request_id}
            if parent is not None:
                body["previous_response_id"] = parent
            requests.append(("/v1/responses", body))
        return requests

    def assert_default_wire(self, probe, expected, **kwargs):
        self.assertEqual(self.invoke(probe, **kwargs), 0)
        self.assertEqual(self.server.posts, [(path, json.dumps(body).encode()) for path, body in expected])
        receipt = json.loads(self.receipt.read_bytes())
        self.assertNotIn("request_options", receipt)
        self.assertNotIn("request_options_json", receipt.get("arguments", {}))

    def assert_options(self, probe, expected, raw, canonical):
        self.assertEqual(self.invoke(probe, "--request-options-json", raw), 0)
        self.assertEqual([(path, json.loads(body)) for path, body in self.server.posts], expected)
        receipt = json.loads(self.receipt.read_bytes())
        self.assertEqual(receipt["request_options"], {"canonical_json": canonical, "sha256": sha(canonical)})
        self.assertNotIn("request_options_json", receipt.get("arguments", {}))

    def test_default_profile_wire(self):
        self.assert_default_wire(profile, self.profile_requests())

    def test_default_speculative_wire_and_legacy_receipt_abbreviations(self):
        for flag in ("--receipt", "--re", "--r"):
            with self.subTest(flag=flag):
                self.server.posts.clear()
                self.assert_default_wire(speculative, self.speculative_requests(), receipt_flag=flag)

    def test_default_concurrency_wire(self):
        self.assert_default_wire(concurrency, self.concurrency_requests())

    def test_profile_options_are_scoped_to_each_gate(self):
        expected = self.profile_requests()
        expected[0][1].update(temperature=.25, reasoning_effort="low")
        expected[1][1].update(top_p=.75)
        for _, body in expected[2:]:
            body.update(reasoning={"effort": "low"})
        self.assert_options(
            profile, expected,
            '{"prefill":{"temperature":0.25,"reasoning_effort":"low"},'
            '"protocol":{"reasoning":{"effort":"low"}},"decode":{"top_p":0.75}}',
            '{"decode":{"top_p":0.75},"prefill":{"reasoning_effort":"low","temperature":0.25},'
            '"protocol":{"reasoning":{"effort":"low"}}}',
        )

    def test_profile_unspecified_gates_keep_their_wire(self):
        expected = self.profile_requests()
        expected[1][1].update(reasoning_effort="low")
        self.assert_options(profile, expected, '{"decode":{"reasoning_effort":"low"}}',
                            '{"decode":{"reasoning_effort":"low"}}')

    def test_speculative_options_apply_to_context_continuation_and_pair(self):
        expected = self.speculative_requests()
        for _, body in expected:
            body.update(temperature=.125, reasoning_effort="low")
        self.assert_options(speculative, expected, '{ "temperature": 0.125, "reasoning_effort": "low" }',
                            '{"reasoning_effort":"low","temperature":0.125}')

    def test_concurrency_options_bind_to_solo_and_stateful_streams(self):
        expected = self.concurrency_requests()
        for _, body in expected:
            body.update(temperature=.5, metadata={"label": "café", "kind": "fixture"})
        self.assert_options(concurrency, expected,
                            '{"temperature":0.5,"metadata":{"label":"café","kind":"fixture"}}',
                            r'{"metadata":{"kind":"fixture","label":"caf\u00e9"},"temperature":0.5}')

    def test_explicit_empty_options_are_bound(self):
        self.assert_options(concurrency, self.concurrency_requests(), " { } ", "{}")

    def assert_refused(self, probe, raw, reason):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
            self.invoke(probe, "--request-options-json", raw)
        self.assertEqual(error.exception.code, 2)
        self.assertIn("--request-options-json:", stderr.getvalue())
        self.assertIn(reason, stderr.getvalue())
        self.assertNotIn(KEY, stderr.getvalue())
        self.assertFalse(self.server.posts)
        self.assertFalse(self.server.gets)
        self.assertFalse(self.receipt.exists())

    def test_refuses_invalid_options_and_owned_request_fields(self):
        common = [
            ('{"temperature":0,"temperature":1}', "duplicate"),
            ('{"metadata":{"key":0,"key":1}}', "duplicate"),
            ('{"metadata":{"number":[NaN]}}', "non-finite"),
            ('{"metadata":{"number":[Infinity]}}', "non-finite"),
            ('{"metadata":{"number":[-1e999]}}', "non-finite"),
            *[(json.dumps({key: None}), f"probe-owned field {key!r}") for key in (
                "model", "messages", "input", "stream", "max_tokens", "max_completion_tokens",
                "max_output_tokens", "store", "ninfer_session", "ninfer_request_id", "previous_response_id",
            )],
        ]
        for probe in (profile, speculative, concurrency):
            cases = [(raw, reason) if probe is not profile else (f'{{"prefill":{raw}}}', reason)
                     for raw, reason in common] + [("[]", "JSON object"), ("null", "JSON object"), ("{", "invalid JSON")]
            if probe is profile:
                cases.extend((('{"unexpected":{}}', "unknown gate"), ('{"decode":false}', "JSON object")))
            for raw, reason in cases:
                with self.subTest(probe=probe.__name__, raw=raw):
                    self.assert_refused(probe, raw, reason)

    def test_refuses_to_record_the_api_key_in_applied_options(self):
        fields = {"metadata": {"label": f"Bearer {KEY}"}}
        for probe in (profile, speculative, concurrency):
            with self.subTest(probe=probe.__name__):
                raw = json.dumps({"decode": fields} if probe is profile else fields)
                with self.assertRaisesRegex(ValueError, "must not contain the API key") as error:
                    self.invoke(probe, "--request-options-json", raw)
                self.assertNotIn(KEY, str(error.exception))
                self.assertFalse(self.server.posts)
                self.assertFalse(self.server.gets)
                self.assertFalse(self.receipt.exists())
