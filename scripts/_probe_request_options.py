"""Validate and bind opt-in request fields for qualification probes."""

from __future__ import annotations

import argparse
from functools import partial
import hashlib
import json
import math
from typing import Any


OWNED_FIELDS = frozenset({
    "model", "messages", "input", "prompt", "instructions",
    "stream", "stream_options", "background", "n", "store",
    "max_tokens", "max_completion_tokens", "max_output_tokens",
    "conversation", "previous_response_id", "ninfer_session", "ninfer_request_id",
    "api_key", "authorization", "x-api-key",
})


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise argparse.ArgumentTypeError("duplicate JSON object key")
        result[key] = value
    return result


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise argparse.ArgumentTypeError("non-finite JSON number")
    return value


def _parse(text: str, *, gates: tuple[str, ...]) -> dict[str, Any]:
    try:
        options = json.loads(text, object_pairs_hook=_unique_object,
                             parse_float=_finite_float, parse_constant=_finite_float)
    except (ValueError, RecursionError) as error:
        raise argparse.ArgumentTypeError(f"invalid JSON: {error}") from None
    if not isinstance(options, dict):
        raise argparse.ArgumentTypeError("must be a JSON object")

    if gates:
        for gate, fields in options.items():
            if gate not in gates:
                raise argparse.ArgumentTypeError(f"unknown gate; allowed gates: {', '.join(gates)}")
            if not isinstance(fields, dict):
                raise argparse.ArgumentTypeError(f"{gate} must be a JSON object")
            _validate_fields(fields)
    else:
        _validate_fields(options)
    return options


def _validate_fields(fields: dict[str, Any]) -> None:
    for key in fields:
        if key in OWNED_FIELDS:
            raise argparse.ArgumentTypeError(f"cannot set probe-owned field {key!r}")


def add_request_options_argument(parser: argparse.ArgumentParser, *, gates: tuple[str, ...] = ()) -> None:
    shape = f"JSON object with request-field objects for {', '.join(gates)} (each optional)" if gates else \
        "JSON object of request fields"
    parser.add_argument("--request-options-json", metavar="JSON", type=partial(_parse, gates=gates),
                        help=f"{shape}; omit to keep the frozen request wire")


def _contains_key(value: Any, api_key: str) -> bool:
    if isinstance(value, str):
        return api_key in value
    if isinstance(value, dict):
        return any(api_key in key or _contains_key(item, api_key) for key, item in value.items())
    if isinstance(value, list):
        return any(_contains_key(item, api_key) for item in value)
    return False


def request_options_binding(options: dict[str, Any] | None, api_key: str) -> dict[str, str] | None:
    if options is None:
        return None
    # Receipts bind the applied options exactly, so do not allow a credential that
    # would have to be redacted after the request.
    if api_key and _contains_key(options, api_key):
        raise ValueError("--request-options-json: must not contain the API key")
    canonical = json.dumps(options, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {"canonical_json": canonical, "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest()}
