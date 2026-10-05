# Notation Link capture contract v1

The `notation-link-core` distribution is hosted in MachineLink during the first build. It contains the small shared `notation_link` Python package and the first MachineLink adapter. ThermalLink and FieldLink depend on an immutable commit of this distribution; they do not fork its envelope or NET integration. The capture wire schema remains `notation.link.capture.v1`. SDK 0.2.0 adds separate runtime/delivery declarations and offline synchronization without changing that capture schema. A wire change requires a new schema/version and explicit adapter migration.

This is an offline acquisition envelope, not a replacement for NET's engine, workspace, identity system, artifact store, or admission model. It has no control API and no cryptographic signing or independent content-hash authority.

## Envelope

- `product`: MachineLink, ThermalLink, FieldLink, or GaugeLink
- `capture_id`: a caller-supplied acquisition label, never a content identity
- `captured_at`: when this capture was declared, ISO 8601 with explicit offset
- `adapter`: fixed adapter ID and version
- `context`: instrument and clock identities, clock time scale, procedure, calibration, uncertainty, source kind, and domain-specific context
- `sources`: exact bytes encoded as base64, byte count, source label, role, filename, media type
- `observations`: explicit source and acquisition-clock references, observation identity and original observation time, plus domain fields
- `states`: connected, data_available, procedure_qualified, physical_hardware_verified
- `authority`: acquisition_record_only

All offline captures set connected, procedure_qualified, and physical_hardware_verified to false. Data availability means an observation record exists, including a recorded missing/overload/error status; it does not mean every reading is usable. Qualification cannot be toggled on through this schema.

Calibration and uncertainty are declaration objects or null for unknown. The adapter preserves declarations without asserting authenticity, validity, calibration applicability, or adequate uncertainty. No scalar uncertainty is promoted into a covariance matrix. Device timestamps, declared capture time, and later NET retention time remain distinct. No time-scale conversion occurs. Clock uncertainty stays unknown when omitted from a declaration or explicitly null.

Raw sources are limited to 1 MiB each, 4 MiB total, 1–32 sources, 10,000 observations, and 8 MiB serialized JSON. Larger camera files need a future bounded large-artifact profile. V0 refuses them rather than stripping bytes or pretending to ingest them.

## Domain boundary

Shared validation checks the envelope, not metrology or source authenticity. Each domain adapter also validates its own fields and reconstructs extracted records from the retained manifest/recording. This detects inconsistent editing; it cannot establish that the source originally came from a real instrument. Synthetic fixtures remain simulated after every export.

Only authored public generic code, interface declarations, and synthetic fixtures are included. No private GaugeLink code or profiles are shared by this distribution.
