# Runtime declarations

The `notation.link.runtime.v1` profile adds bounded, caller-supplied identity and
clock declarations beside an existing capture. It does not change
`notation.link.capture.v1`, authenticate a device, or qualify hardware. A valid
declaration always reports `UNVERIFIED`.

## Implemented contract

`notation_link.declarations` exposes:

- `unknown_runtime_declaration()`: a fresh object with all five device fields
  and all four clock roles set to null, with recorded-data-only READ scope.
- `validate_runtime_declaration(value)`: returns the exact input object after
  validation, without normalizing or mutating it. Invalid values raise
  `ValueError`. Callers that need an independent snapshot must copy or serialize
  the value; validation does not freeze a mutable Python object.

Every field is required, and extra fields are rejected at every object level:

| Field | Required value |
| --- | --- |
| `schema` | `notation.link.runtime.v1` |
| `device` | Object with `device_id`, `hardware_revision`, `firmware_id`, `gateware_id`, and `configuration_id`; each a nonempty string or null |
| `permissions` | Exactly `["READ"]` |
| `clocks` | Object with exactly `device`, `acquisition`, `gateway`, and `net_ingest`; each a clock object or null |
| `verification` | `UNVERIFIED` |
| `identity_authentication` | `not_established` |
| `states` | Exactly `procedure_qualified: false` and `physical_hardware_verified: false` |

READ describes access to already recorded data only. It is neither a permission
grant on live equipment nor a discovered device capability. CONFIGURE,
CALIBRATE, UPDATE, and CONTROL are not accepted. Known identifiers remain caller
claims. Missing firmware, gateware, configuration, or device identity remains
null; supplying a label does not establish its provenance.

## Clock roles and units

A non-null clock has exactly `id`, `time_scale`, `timestamp`, and
`uncertainty_s`. The first three are nonempty strings. Use a null role when a
complete clock declaration is unavailable rather than inventing a clock.

- `device`: a clock associated with the source device
- `acquisition`: the acquisition clock declared by the caller
- `gateway`: a separately declared gateway clock
- `net_ingest`: a separately declared NET-ingest clock, if known

For the `UTC` time scale, the timestamp must be ISO 8601 with an explicit UTC
offset, such as `2026-01-01T12:00:03Z` or `2026-01-01T14:00:03+02:00`. Case and
surrounding whitespace in the UTC scale label are recognized for this check,
but the original label and timestamp are preserved. The validator does not
normalize offsets or timestamp precision.

All other time-scale labels are opaque caller declarations. GPS, TAI, device
ticks, or another named scale retain their original timestamp text verbatim.
For example, `"time_scale": "GPS", "timestamp": "week=2399;sow=129618.125"`
is retained without interpretation. Numeric timestamps are rejected: units,
epochs, tick frequencies, and leap-second rules are never guessed. Validating
opaque text does not establish that it is meaningful in the named time scale.

`uncertainty_s` is either null or a finite, nonnegative JSON number in seconds.
Booleans, NaN, infinity, negative values, and integers beyond the finite numeric
profile are rejected. Null is not replaced by zero. Strings are at most 4,096
characters, and serialized declarations are at most 64 KiB of UTF-8 JSON using
the shared `json_bytes` serializer. Duplicate JSON keys are rejected when input
bytes are read with the shared `parse_json` function.

No clock is copied into another role, inferred from capture timestamps, filled
with the current system time, or compared to establish synchronization. In
particular, a caller's `net_ingest` field does not prove NET retention occurred.
The actual retention result belongs to the NET gateway, separately from these
claims.

## Capture and authority boundary

The declaration is a separate object. It neither edits capture context nor
rewrites original source bytes, observation timestamps, measurement units,
calibration declarations, or uncertainty. Capture validation remains required
independently. An all-unknown runtime declaration is valid: this profile adds
no device-identity, calibration, or proof prerequisite to raw retention.

[The example](../examples/runtime.json) contains only synthetic fixture labels
and an explicitly unverified acquisition clock. It is not evidence of a
connected instrument or a tested physical device.

Authenticated discovery, clock synchronization evidence, ClockSync binding,
firmware or gateware verification, live transports, device configuration,
calibration changes, and physical qualification remain proposed work. This
profile introduces no hash authority, proof system, independent admission
decision, NET engine, or control API.
