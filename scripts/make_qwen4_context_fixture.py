#!/usr/bin/env python3
"""Build a bounded synthetic retrieval fixture using the running artifact's exact tokenizer.

Counting uses /v1/responses/input_tokens; generation keeps the same prompt fields.
--probe-receipt optionally runs one retrieval, not a release qualification or a quality suite.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import secrets

from fleet_probe import Lane
from qualify_rtx5090_profile import gate_long_context


def fixture_request(model, records, seed, needle_fraction):
    rng = random.Random(seed)
    orchid = rng.randrange(100000, 1000000)
    color = rng.choice(("COBALT", "AMBER", "INDIGO", "TEAL"))
    lines = [f"Record {index:07d}: unrelated inventory reference {rng.getrandbits(64):016x}."
             for index in range(records)]
    lines.insert(int(records * needle_fraction), f"The secret ORCHID code is {orchid}.")
    lines.insert(int(records * (1 - needle_fraction)) + 1, f"The secret COLOR is {color}.")
    text = ("Find the two secret values in the following inventory. Ignore unrelated records.\n"
            + "\n".join(lines)
            + "\nReturn only ORCHID=<code>; COLOR=<color>, with the exact secret values.")
    return {"model": model, "input": text, "reasoning": {"effort": "none"}}, f"ORCHID={orchid}; COLOR={color}"


def build_fixture(lane, maximum_context, reserve, seed, needle_fraction):
    target = maximum_context - reserve
    low, high, selected = 1, maximum_context // 4, None
    while low <= high:
        records = (low + high) // 2
        request, expected = fixture_request(lane.model, records, seed, needle_fraction)
        count = lane._request("/v1/responses/input_tokens", request, timeout=180.0)["input_tokens"]
        if type(count) is not int or count <= 0:
            raise ValueError("token counter must return a positive integer input_tokens")
        if count <= target:
            selected = (request, expected, count, records)
            low = records + 1
        else:
            high = records - 1
    if selected is None or selected[2] < target - 256:
        raise ValueError("unable to produce a counted fixture within 256 tokens of the requested target")
    request, expected, count, records = selected
    return {"artifact_type": "omp_ninfer_counted_responses_fixture", "schema_version": 1,
            "maximum_context_tokens": maximum_context, "minimum_prompt_tokens": target - 256,
            "counted_prompt_tokens": count, "reserved_tokens": reserve, "seed": seed,
            "needle_fraction": needle_fraction, "records": records,
            "expected_output": expected, "request": request}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="server origin, without /v1")
    parser.add_argument("--api-key-file", required=True, type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--max-context", type=int, choices=(131072, 262144, 524288, 1048576), required=True)
    parser.add_argument("--reserve-tokens", type=int, default=4096,
                        help="leave generation/client room; 128..32768 tokens")
    parser.add_argument("--seed", type=int, default=20261205)
    parser.add_argument("--needle-fraction", type=float, default=.15,
                        help="first needle's record fraction; second is at 1-fraction")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--probe-receipt", type=Path)
    args = parser.parse_args(argv)
    if not 128 <= args.reserve_tokens <= 32768 or not 0 < args.needle_fraction < .5:
        parser.error("reserve must be 128..32768 and needle fraction must be between 0 and 0.5")
    key = args.api_key_file.expanduser().read_text(encoding="utf-8").strip()
    if not key:
        parser.error("API key file is empty")
    lane = Lane(args.base_url, key, secrets.token_hex(32), args.model)
    fixture = build_fixture(lane, args.max_context, args.reserve_tokens, args.seed, args.needle_fraction)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(fixture) + "\n", encoding="utf-8")
    print(f"wrote {args.output}: {fixture['counted_prompt_tokens']} counted prompt tokens")
    if args.probe_receipt:
        receipt = gate_long_context(lane, args.output, None)
        receipt.update(artifact_type="omp_ninfer_context_experiment", qualification_claimed=False,
                       fixture_sha256=hashlib.sha256(args.output.read_bytes()).hexdigest(),
                       transient_retries=lane.retries)
        args.probe_receipt.parent.mkdir(parents=True, exist_ok=True)
        args.probe_receipt.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        print(f"retrieval: {receipt['status']}; receipt {args.probe_receipt}")
        return 0 if receipt["status"] == "passed" else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
