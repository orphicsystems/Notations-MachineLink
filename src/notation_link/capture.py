"""Public acquisition envelope, deliberately without sealing or acceptance logic."""
from __future__ import annotations

import base64
import binascii
from copy import deepcopy
from datetime import datetime
import math

from .io import MAX_RAW_BYTES, json_bytes, validate_json_tree

SCHEMA = "notation.link.capture.v1"
MAX_TOTAL_RAW_BYTES = 4 * MAX_RAW_BYTES
PRODUCTS = {"MachineLink", "ThermalLink", "FieldLink", "GaugeLink"}


def text(value, label="text"):
    if type(value) is not str or not value.strip() or len(value) > 4096:
        raise ValueError(f"Invalid {label}")
    return value


def timestamp(value):
    try:
        date = datetime.fromisoformat(text(value, "timestamp"))
    except (TypeError, ValueError) as exc:
        raise ValueError("Require an ISO 8601 timestamp with explicit UTC offset") from exc
    if date.tzinfo is None or date.utcoffset() is None:
        raise ValueError("Timestamp requires an explicit UTC offset")
    return value


def number(value, label="number"):
    if type(value) not in {int, float} or not math.isfinite(value):
        raise ValueError(f"Invalid finite {label}")
    return value


def exact_keys(value, required):
    if type(value) is not dict or set(value) != set(required):
        raise ValueError("Object fields differ from the declared contract: " + ", ".join(sorted(required)))


def source(source_id, raw, *, media_type, role, filename):
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_RAW_BYTES:
        raise ValueError("Each raw source must contain 1 byte to 1 MiB")
    return {"source_id": text(source_id), "media_type": text(media_type),
            "role": text(role), "filename": text(filename), "byte_count": len(raw),
            "bytes_b64": base64.b64encode(raw).decode("ascii")}


def make_capture(*, product, capture_id, captured_at, adapter, context, sources, observations):
    value = {"schema": SCHEMA, "product": product, "capture_id": capture_id,
             "captured_at": captured_at, "adapter": adapter, "context": context,
             "states": {"connected": False, "data_available": bool(observations),
                        "procedure_qualified": False, "physical_hardware_verified": False},
             "authority": "acquisition_record_only", "sources": sources,
             "observations": observations}
    validate_capture(value)
    return deepcopy(value)


def validate_capture(value):
    validate_json_tree(value)
    exact_keys(value, {"schema", "product", "capture_id", "captured_at", "adapter", "context",
                       "states", "authority", "sources", "observations"})
    if value["schema"] != SCHEMA or value["product"] not in PRODUCTS:
        raise ValueError("Unsupported Link capture schema or product")
    text(value["capture_id"])
    timestamp(value["captured_at"])
    exact_keys(value["adapter"], {"id", "version"})
    for item in value["adapter"].values():
        text(item)
    if type(value["context"]) is not dict:
        raise ValueError("Require acquisition context")
    for name in {"instrument", "clock", "procedure", "calibration", "uncertainty", "source_kind"}:
        if name not in value["context"]:
            raise ValueError("Missing acquisition context: " + name)
    if value["context"]["source_kind"] not in {"simulated", "recorded_observation", "reference"}:
        raise ValueError("Declare simulated, recorded_observation, or reference origin")
    for name in {"instrument", "clock"}:
        obj = value["context"][name]
        if type(obj) is not dict or "id" not in obj:
            raise ValueError("Require declared " + name + " identity")
        text(obj["id"])
    text(value["context"]["clock"].get("time_scale"), "declared clock time scale")
    for name in {"procedure", "calibration", "uncertainty"}:
        if value["context"][name] is not None and type(value["context"][name]) is not dict:
            raise ValueError(name + " must be a declaration object or null for unknown")
    if value["authority"] != "acquisition_record_only":
        raise ValueError("Capture cannot grant control, acceptance, or evidence authority")
    exact_keys(value["states"], {"connected", "data_available", "procedure_qualified", "physical_hardware_verified"})
    if any(type(x) is not bool for x in value["states"].values()):
        raise ValueError("States must be booleans")
    if any(value["states"][name] for name in {"connected", "procedure_qualified", "physical_hardware_verified"}):
        raise ValueError("Offline captures cannot establish connection or physical qualification")
    sources = value["sources"]
    if type(sources) is not list or not 1 <= len(sources) <= 32:
        raise ValueError("Require 1..32 raw sources")
    ids, total = set(), 0
    for item in sources:
        exact_keys(item, {"source_id", "media_type", "role", "filename", "byte_count", "bytes_b64"})
        for name in {"source_id", "media_type", "role", "filename"}:
            text(item[name])
        if item["source_id"] in ids:
            raise ValueError("Duplicate source identity")
        ids.add(item["source_id"])
        try:
            raw = base64.b64decode(item["bytes_b64"], validate=True)
        except (ValueError, TypeError, binascii.Error) as exc:
            raise ValueError("Invalid raw source encoding") from exc
        if type(item["byte_count"]) is not int or item["byte_count"] != len(raw) or not 1 <= len(raw) <= MAX_RAW_BYTES:
            raise ValueError("Raw source size differs or exceeds profile")
        total += len(raw)
    if total > MAX_TOTAL_RAW_BYTES:
        raise ValueError("Raw source total exceeds 4 MiB")
    observations = value["observations"]
    if type(observations) is not list or len(observations) > 10000:
        raise ValueError("Require at most 10000 observations")
    if value["states"]["data_available"] != bool(observations):
        raise ValueError("Data availability differs from observation presence")
    for item in observations:
        if type(item) is not dict:
            raise ValueError("Require observation objects")
        for name in {"observation_id", "source_id", "observed_at", "clock_id"}:
            if name not in item:
                raise ValueError("Missing observation field: " + name)
            text(item[name])
        timestamp(item["observed_at"])
        if item["source_id"] not in ids:
            raise ValueError("Observation source is not retained")
        if item["clock_id"] != value["context"]["clock"]["id"]:
            raise ValueError("Observation clock differs from acquisition clock")
    if len({x["observation_id"] for x in observations}) != len(observations):
        raise ValueError("Duplicate observation identity")
    json_bytes(value)
    return value
