"""Strict, bounded CSV recordings; never connects to equipment."""
from __future__ import annotations

import csv
import io
import base64
from pathlib import Path

from notation_link.capture import exact_keys, make_capture, number, source, text, timestamp, validate_capture
from notation_link.io import json_bytes, parse_json, read_file

HEADER = ["observed_at", "channel", "value", "unit", "status"]
STATUSES = {"ok", "missing", "overload", "error"}


def ingest(recording_path, metadata_path):
    raw = read_file(recording_path)
    metadata_raw = read_file(metadata_path)
    meta = parse_json(metadata_raw)
    exact_keys(meta, {"capture_id", "captured_at", "context"})
    context = meta["context"]
    if type(context) is not dict or type(context.get("clock")) is not dict:
        raise ValueError("Require declared acquisition clock")
    clock_id = text(context["clock"].get("id"), "clock identity")
    observations = _parse_recording(raw, clock_id)
    capture = make_capture(product="MachineLink", capture_id=meta["capture_id"],
                           captured_at=meta["captured_at"], context=context,
                           adapter={"id": "machinelink.recorded-csv", "version": "0.1.0"},
                           sources=[source("recording", raw, media_type="text/csv", role="recorded_response",
                                           filename=Path(recording_path).name),
                                    source("metadata", metadata_raw, media_type="application/json",
                                           role="acquisition_declaration", filename=Path(metadata_path).name)],
                           observations=observations)
    return validate(capture)


def _parse_recording(raw, clock_id):
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True)
        if next(reader, None) != HEADER:
            raise ValueError("Recorded CSV requires exact header: " + ",".join(HEADER))
        observations = []
        for row_number, row in enumerate(reader, start=2):
            if len(row) != 5:
                raise ValueError(f"Row {row_number} must have five fields")
            observed_at, channel, value, unit, status = row
            timestamp(observed_at)
            text(channel, "channel")
            text(unit, "unit")
            if status not in STATUSES:
                raise ValueError(f"Row {row_number} has unknown instrument status")
            if status == "ok":
                try:
                    scalar = number(float(value), "reading")
                except ValueError as exc:
                    raise ValueError(f"Row {row_number} needs a finite reading") from exc
            else:
                if value != "":
                    raise ValueError(f"Row {row_number} non-ok status requires an empty value")
                scalar = None
            observations.append({"observation_id": f"sample-{row_number - 1}",
                                 "source_id": "recording", "observed_at": observed_at,
                                 "clock_id": clock_id, "channel": channel, "value": scalar,
                                 "unit": unit, "status": status, "source_row": row_number})
            if len(observations) > 10000:
                raise ValueError("Recording exceeds 10000 samples")
    except (UnicodeError, csv.Error) as exc:
        raise ValueError("Recording is not valid UTF-8 CSV") from exc
    if not observations:
        raise ValueError("Recording has no observations")
    return observations


def validate(capture):
    validate_capture(capture)
    if capture["product"] != "MachineLink" or capture["adapter"] != {"id": "machinelink.recorded-csv", "version": "0.1.0"}:
        raise ValueError("Require the MachineLink recorded CSV adapter")
    sources = {item["source_id"]: item for item in capture["sources"]}
    if set(sources) != {"recording", "metadata"}:
        raise ValueError("Require recording and metadata sources")
    if sources["recording"]["role"] != "recorded_response" or sources["recording"]["media_type"] != "text/csv":
        raise ValueError("Require recorded CSV source")
    if sources["metadata"]["role"] != "acquisition_declaration" or sources["metadata"]["media_type"] != "application/json":
        raise ValueError("Require acquisition metadata source")
    meta = parse_json(base64.b64decode(sources["metadata"]["bytes_b64"], validate=True))
    exact_keys(meta, {"capture_id", "captured_at", "context"})
    if json_bytes(meta) != json_bytes({key: capture[key] for key in meta}):
        raise ValueError("Capture metadata differs from its retained declaration")
    expected = _parse_recording(base64.b64decode(sources["recording"]["bytes_b64"], validate=True),
                                capture["context"]["clock"]["id"])
    if json_bytes(expected) != json_bytes(capture["observations"]):
        raise ValueError("Observations differ from the retained recorded responses")
    for row in capture["observations"]:
        exact_keys(row, {"observation_id", "source_id", "observed_at", "clock_id", "channel", "value", "unit", "status", "source_row"})
        text(row["channel"])
        text(row["unit"])
        if row["status"] not in STATUSES:
            raise ValueError("Unknown instrument status")
        if row["status"] == "ok":
            number(row["value"], "reading")
        elif row["value"] is not None:
            raise ValueError("Non-ok readings cannot contain a numeric value")
        if type(row["source_row"]) is not int or row["source_row"] < 2:
            raise ValueError("Invalid source row")
    return capture
