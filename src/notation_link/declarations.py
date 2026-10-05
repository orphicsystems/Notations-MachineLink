"""Bounded caller declarations; no device authentication or clock conversion."""
from __future__ import annotations

import math

from .capture import exact_keys, text, timestamp
from .io import json_bytes

RUNTIME_SCHEMA = "notation.link.runtime.v1"
MAX_RUNTIME_JSON_BYTES = 64 * 1024
DEVICE_FIELDS = ("device_id", "hardware_revision", "firmware_id", "gateware_id", "configuration_id")
CLOCK_ROLES = ("device", "acquisition", "gateway", "net_ingest")
_CLOCK_FIELDS = {"id", "time_scale", "timestamp", "uncertainty_s"}
_STATE_FIELDS = {"procedure_qualified", "physical_hardware_verified"}


def _fields(value, required):
    # Check shape before traversing values. A nested/aliased in-memory value
    # must not multiply work before its obviously invalid shape is refused.
    if type(value) is not dict or len(value) != len(required):
        raise ValueError("Runtime declaration object differs from the declared fields")
    exact_keys(value, required)


def unknown_runtime_declaration():
    """Return a fresh, explicitly unverified recorded-data-only declaration.

    Unknown identifiers and clock roles stay null. READ describes the scope of
    this offline record, not a discovered capability or live-device permission.
    """
    return {
        "schema": RUNTIME_SCHEMA,
        "device": {name: None for name in DEVICE_FIELDS},
        "permissions": ["READ"],
        "clocks": {role: None for role in CLOCK_ROLES},
        "verification": "UNVERIFIED",
        "identity_authentication": "not_established",
        "states": {"procedure_qualified": False, "physical_hardware_verified": False},
    }


def validate_runtime_declaration(value):
    """Return the same declaration without changing any value, or raise ValueError.

    Validation establishes syntax and bounds only. UTC timestamps require an
    explicit offset. Other time scales retain opaque timestamp text, including
    original GPS/TAI values; this function never infers units or converts time.
    """
    _fields(value, {"schema", "device", "permissions", "clocks", "verification",
                    "identity_authentication", "states"})
    if value["schema"] != RUNTIME_SCHEMA:
        raise ValueError("Unsupported Link runtime declaration schema")
    if value["verification"] != "UNVERIFIED":
        raise ValueError("Runtime declarations must remain explicitly UNVERIFIED")
    if value["identity_authentication"] != "not_established":
        raise ValueError("Runtime declarations cannot authenticate an identity")
    if type(value["permissions"]) is not list or value["permissions"] != ["READ"]:
        raise ValueError("Runtime declarations permit recorded-data READ only")
    _fields(value["states"], _STATE_FIELDS)
    if any(type(item) is not bool or item for item in value["states"].values()):
        raise ValueError("Runtime declarations cannot establish procedure or hardware qualification")

    _fields(value["device"], DEVICE_FIELDS)
    for name, item in value["device"].items():
        if item is not None:
            text(item, name)

    _fields(value["clocks"], CLOCK_ROLES)
    for role, clock in value["clocks"].items():
        if clock is None:
            continue
        _fields(clock, _CLOCK_FIELDS)
        for name in ("id", "time_scale", "timestamp"):
            text(clock[name], role + " clock " + name)
        # Recognize the standard scale even if a caller varies its case or
        # surrounding whitespace, without rewriting the original declaration.
        if clock["time_scale"].strip().upper() == "UTC":
            timestamp(clock["timestamp"])
        uncertainty = clock["uncertainty_s"]
        if uncertainty is not None:
            if type(uncertainty) not in {int, float}:
                raise ValueError("Clock uncertainty_s must be a finite nonnegative number or null")
            try:
                finite = math.isfinite(uncertainty)
            except OverflowError as exc:
                raise ValueError("Clock uncertainty_s exceeds the finite numeric profile") from exc
            if not finite or uncertainty < 0:
                raise ValueError("Clock uncertainty_s must be a finite nonnegative number or null")

    try:
        raw = json_bytes(value)
    except UnicodeError as exc:
        raise ValueError("Runtime declaration must encode as UTF-8 JSON") from exc
    if len(raw) > MAX_RUNTIME_JSON_BYTES:
        raise ValueError("Runtime declaration exceeds the 64 KiB profile")
    return value
