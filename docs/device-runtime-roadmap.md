# Device Runtime, Link Protocol, and NET Gateway

Notation Link is one family with one evolving acquisition contract. The intended layering is Device Runtime on the instrument/gateway, Link Protocol for the transport-independent record, and a Device Gateway inside the existing NET architecture. NET remains the evidence, computation, workspace, and validation substrate. This roadmap introduces no second NET engine, store, state ledger, or proof authority.

## Historical 0.1.0 foundation

| Requirement | Present implementation | Remaining qualification/work |
| --- | --- | --- |
| Instrument and measurement identity | Declared instrument ID, adapter ID/version, capture label, source and observation references | Authenticated device identity; prescribed hardware, firmware, gateware, and configuration identities |
| Capability declaration | Offline adapter identity and explicit acquisition-only authority | Capability negotiation/discovery and a mandatory `CONTROL: NONE` declaration |
| Raw evidence | Exact original file/recording bytes and manifest declarations | Device-origin byte commitments, large radiometric objects, waveforms, and bounded streaming |
| Measurement stages | Recorded scalar or manifest-declared observation with original source preserved | First-class raw, calibrated, derived, inferred, and decision stage lineage; no automatic promotion between stages |
| Calibration and uncertainty | Original declaration objects or null; no invented calibration or zero uncertainty | Authenticity, applicability, propagation, procedure-specific qualification and traceability |
| Time | Original observation timestamp, declared acquisition clock ID/time scale, capture timestamp, separate NET retention timestamp | Separate device/acquisition/gateway/NET-ingest clock roles, ClockSync binding, quality and synchronization evidence |
| Local/offline use | Bounded local file ingestion and atomic create-only output | Durable acquisition queue, reconnect state machine, acknowledgements, retry/resume and idempotent sync |
| Transport | Local recorded files | Bounded framing and physical adapters for USB/serial/BLE/IP/CAN, with hardware testing |
| NET integration | Optional call to installed NET artifact/validation/retention APIs | Device discovery, authentication, identity resolution and operation-specific admission within NET |
| Permissions and updates | No configuration, calibration change, firmware/gateware update, or control API | Separate READ, CONFIGURE, CALIBRATE, UPDATE, CONTROL permission boundaries and audit trails |
| Security | Strict bounded input parsing and create-only output | Authenticated communication, signed firmware/gateware, secure key lifecycle, rollback resistance, and update authorization |
| Dashplate | Explicit connection/data/qualification states in machine-readable output | An operational view backed by the real device/gateway/NET state transitions |

Free-form context can retain a caller's extra identity or timing declarations, but that alone does not implement or qualify the corresponding protocol feature. The initial envelope is a file-oriented precursor to Link Protocol, not a production wire-protocol specification.

## First physical chain to prove

GaugeLink is intended to be the first device implementation: caliper → MCU → Device Runtime → Link Protocol → existing NET → part/cavity/lot inspection record → Dashplate. Qualification must show raw bytes, device and firmware/gateware/configuration identity, clocks, units, calibration identity, uncertainty, context, and verification status surviving the whole chain.

No physical step in that chain has been verified by the public MachineLink, ThermalLink, or FieldLink prototypes. Their synthetic fixtures establish software behavior only.

## Next acceptance gates

1. Version a narrow device identity/capability and measurement-stage extension without changing existing capture meanings.
2. Define bounded frames, explicit clock roles, and source references before adding a live transport.
3. Specify acquisition sequence IDs and acknowledged, idempotent synchronization into NET's existing identities and retention model. A repeated file import is not an ACK protocol.
4. Qualify one passive caliper/MCU adapter with the required electrical interface and protection.
5. Test the device-to-NET-to-Dashplate chain under disconnection, duplicate delivery, malformed data, clock uncertainty, and unqualified calibration.

Configuration, calibration changes, firmware/gateware updates, and machine control remain separately authorized and qualified work. Acquisition support never confers actuation authority.


## Proposed per-function verification gates

A later boundary extension may distinguish Filter, Computation, Proof, Verification, and Gate identities. Evidence-preserving parsing, calibrated transformations, derived computation, verification results, and permission to execute are separate facts. A successful proof of committed computation does not establish the truth of a physical observation, applicable calibration, procedural fitness, or machine-control authority.

Raw retention should remain possible when calibration, uncertainty, or a computation proof is unknown. The current file profile already preserves null calibration/uncertainty without a proof requirement. A future quarantine path should also preserve records whose device identity cannot yet be resolved; this version requires a declared instrument label and does not implement an unresolved-identity quarantine queue.

Future gates should apply to individual functions such as displaying raw data, deriving a calibrated value, comparing a tolerance, releasing an inspection, or invoking control. They must avoid turning a single connected/valid flag into blanket authority. Device-to-NET verification need not be symmetric: an edge device can emit retained evidence while NET performs more expensive verification. Equivalent representations need explicit unit, precision, schema, identity, and transformation contracts; this version performs no such conversion or equivalence proof.

SP1 is a proposed optional computation-proof mechanism at an appropriate host or gateway layer, not an implemented dependency or a mandatory MCU feature. No proof generation, proof verification, executable gate policy, model distribution, or new control capability is part of the 0.1.0 release. Any future gate must use NET's existing authority boundary and preserve raw evidence when a higher-level operation is refused.


## 0.2.0 offline increment

The [offline runtime](offline-runtime.md) now implements the recorded-data part of the buffer/gateway boundary: immutable local SQLite queue entries, caller-key idempotency, frozen NET-owned prepared bytes, target binding, and acknowledged duplicate-free delivery to an exclusively used local POSIX NET workspace. It also adds bounded unverified hardware/firmware/gateware/configuration declarations and separate nullable device/acquisition/gateway/NET-ingest clock roles. ThermalLink and FieldLink reuse this shared implementation.

These additions do not implement device discovery, live framing/transports, authenticated identity, hardware clocks, signed updates, executable proof/gate policies, or the physical caliper-to-Dashplate chain. Local custody remains the default. Proposed private/derived/consortium/public contribution classes, approved transformations, signed optional models, and residual feedback require later bounded authorization and implementation; a classification label alone grants no permission to share or train. No telemetry, external upload, or model/key infrastructure is included. Fleet/price/competitive superiority remains an unverified hypothesis.
