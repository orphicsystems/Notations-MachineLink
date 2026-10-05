"""Optional adapter to installed NET APIs; no copied NET implementation."""
from .capture import validate_capture, text, timestamp
from .io import json_bytes

REFERENCE_COMMIT = "bbbfd9b01c1f398ff4513330c8d858d2fbb0a241"


def retain_capture(capture, *, dataset_id, recorded_at, revision=1, parent_source_id=None):
    """Ask NET to seal and retain the complete envelope as an artifact.

    The exact payload is reconstructible as json_bytes(native['metadata']['link_capture']).
    Source bytes live in the retained capture; Link does not create hashes, custody
    claims, state admission, or metrological qualification.
    """
    validate_capture(capture)
    text(dataset_id)
    timestamp(recorded_at)
    if type(revision) is not int or not 1 <= revision <= 9007199254740991:
        raise ValueError("Revision must be a positive safe integer")
    return _retain_payload(capture, metadata_key="link_capture", capture_id=capture["capture_id"],
                           dataset_id=dataset_id, recorded_at=recorded_at,
                           revision=revision, parent_source_id=parent_source_id)


def _retain_payload(value, *, metadata_key, capture_id, dataset_id, recorded_at, revision=1, parent_source_id=None):
    try:
        from ciw.control_contracts import artifact, validate_artifact
        from ciw.data_sources import retain_record
    except ImportError as exc:
        raise ValueError("NET retention is optional and unavailable. Install a NET build exposing control_contracts.artifact and data_sources.retain_record; see docs/net-handoff.md.") from exc
    payload = json_bytes(value)
    native = artifact(payload, media_type="application/vnd.notation.link.capture+json",
                      producer="notation-link-core/0.2.0", experiment_id=capture_id,
                      metadata={metadata_key: value, "payload_serialization": "notation-link-core/0.1.0 json_bytes"})
    validate_artifact(native, payload)
    return retain_record(native, dataset_id=dataset_id, revision=revision,
                         parent_source_id=parent_source_id, recorded_at=recorded_at,
                         data_family="artifact")


def validate_delivery(delivery):
    """Check the common immutable transport declaration without granting authority."""
    from .capture import exact_keys
    from .declarations import validate_runtime_declaration
    exact_keys(delivery, {"schema", "delivery_id", "enqueued_at", "capture", "runtime_declaration"})
    if delivery["schema"] != "notation.link.delivery.v1":
        raise ValueError("Unsupported delivery envelope")
    text(delivery["delivery_id"])
    timestamp(delivery["enqueued_at"])
    validate_capture(delivery["capture"])
    validate_runtime_declaration(delivery["runtime_declaration"])
    return delivery


def retain_delivery(delivery, *, dataset_id, recorded_at):
    """Retain a fixed acquisition/runtime envelope through the same NET APIs."""
    validate_delivery(delivery)
    text(dataset_id)
    timestamp(recorded_at)
    return _retain_payload(delivery, metadata_key="link_delivery", capture_id=delivery["capture"]["capture_id"],
                           dataset_id=dataset_id, recorded_at=recorded_at)
