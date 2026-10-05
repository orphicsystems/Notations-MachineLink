# Notation MachineLink

**Modern interfaces for equipment worth keeping.**

Keep useful instruments in service while making their readings easier to collect, inspect, and reuse. MachineLink is the read-only acquisition member of the Notation Link family: a modern evidence interface for legacy equipment.

The intended adapter surface includes serial instruments, scales, legacy DAQ, temperature controllers, and supported read interfaces. V0 starts with recorded responses and local files. Live serial/RS-485/Modbus/PLC integration requires a separate tested adapter and physical/electrical qualification.

## Where this fits

**Notation Link** is one retrofit-instrument connectivity family. Keep useful equipment, own your data, add capability.

| Product | Connection |
| --- | --- |
| GaugeLink | Gauge → QC/metrology inspection record |
| [MachineLink](https://github.com/atomtrapping/Notations-MachineLink) | Instrument or machine → synchronized data record |
| [ThermalLink](https://github.com/atomtrapping/Notations-ThermalLink) | Thermal instrument → asset inspection |
| [FieldLink](https://github.com/atomtrapping/Notations-FieldLink) | Measurement/location → spatial asset |

[Notation Engineering Terminal (NET)](https://github.com/atomtrapping/Notations-Engineering-Terminal) is the common computational and evidence substrate. Link adapters preserve acquisition context; NET owns evidence identities, retention, validation, and downstream workspaces. These projects do not introduce another computation engine, evidence store, or proof authority. ConditionLink is a future family direction, not an implemented product here.

## First build

- Parse a bounded, explicitly documented recorded-response format
- Preserve exact raw bytes, instrument identity, source timestamps, units, calibration declarations, and uncertainty
- Keep acquisition separate from command/control: no write, zero, tare, setpoint, or motion commands
- Export retained evidence through NET's public contracts

The offline Python core and CLI parse the documented CSV recording format, retain the exact recording and metadata bytes, reconstruct observations during inspection, and refuse inconsistent records. No live serial, USB, Modbus, PLC, or machine integration has been implemented or physically tested.

## Run the prototype

Python 3.11 or newer. No runtime dependencies for the offline core.

```sh
python -m pip install .
machinelink ingest examples/recorded_scale.csv --metadata examples/metadata.json --output output/capture.json
machinelink inspect output/capture.json
python -m unittest discover -s tests -v
```

The example is synthetic and includes an overload reading with a null value. Outputs are create-only: choose a new filename to repeat a capture. Unknown calibration and uncertainty remain null. Input files are bounded to 1 MiB each; the exact CSV header is observed_at,channel,value,unit,status. Timestamps require explicit offsets. Non-ok statuses require empty values. No unit, clock, or calibration conversion occurs.

## Shared core and NET

This repository hosts notation-link-core 0.2.0, the small shared public contract used by the Link family. Product adapters supply domain semantics; one envelope preserves identity, source bytes, clock declarations, uncertainty, and honest instrument states. See [the shared contract](docs/shared-contract.md).

An [optional NET handoff](docs/net-handoff.md) uses NET's public artifact and retained-data APIs. It is separately gated on a compatible NET build and never copies NET implementation or invents a second evidence authority.

## Honest instrument states

Connection, data availability, and procedure qualification are independent. A file that parses successfully does not establish a physical connection, trustworthy calibration, sufficient uncertainty, procedural fitness, or permission to control equipment. Physical hardware is unverified in the first build. Synthetic examples must remain labelled synthetic.

## Interface direction

A retro-digital instrument character with clear hierarchy, restrained colour, readable units, and visible uncertainty. Dashplate is the future presentation surface where it earns its place; no decorative dashboard is required to establish the acquisition contract.

## Development boundaries

Only newly authored public code and synthetic fixtures belong in this repository. Private instrument profiles, customer captures, credentials, and GaugeLink implementation details must stay out. No software license has been selected yet; public visibility alone is not a license grant.

## Product surfaces and hardware direction

The intended company/product surface is notations.io. The intended technical and operational surface for NET and Dashplate is notation.systems. These are positioning decisions, not a deployment or domain-availability claim.

The future shared hardware direction is Link µ (MCU), Link I/O (MCU with optional Lattice FPGA for deterministic timing and protocol capture), and Link Compute (application processor). No board, firmware, gateware, or device compatibility is shipped in this prototype. FPGA logic does not replace the required transceivers, isolation, ADCs, level translation, or electrical protection.

The [Device Runtime / Link Protocol / NET Gateway roadmap](docs/device-runtime-roadmap.md) maps this file-based slice to the shared instrument-to-NET architecture. Firmware, authenticated discovery, durable acknowledged sync, live transports, and the physical caliper-to-Dashplate chain remain future, unverified work.


## Durable offline delivery

The shared [offline runtime](docs/offline-runtime.md) now queues immutable captures, freezes one NET-native artifact per delivery, and synchronizes into an exclusively used local NET workspace. An acknowledgement is recorded only after durable workspace persistence and actual retained-source reopening. Repeated delivery reuses the same bytes and cannot duplicate the accepted source.

`link-runtime enqueue`, `prepare`, `sync`, and `status` work across the Link family. Explicit device/firmware/gateware/configuration and four clock-role declarations remain unverified; unknown calibration or identity does not become a success claim. No live hardware, control, remote sharing, or proof infrastructure is added.
