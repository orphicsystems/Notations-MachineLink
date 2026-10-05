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

An offline Python core and CLI are being developed in the initial draft pull request. This main-branch landing page establishes the product and safety boundaries; it does not claim a shipped hardware integration.

## Honest instrument states

Connection, data availability, and procedure qualification are independent. A file that parses successfully does not establish a physical connection, trustworthy calibration, sufficient uncertainty, procedural fitness, or permission to control equipment. Physical hardware is unverified in the first build. Synthetic examples must remain labelled synthetic.

## Interface direction

A retro-digital instrument character with clear hierarchy, restrained colour, readable units, and visible uncertainty. Dashplate is the future presentation surface where it earns its place; no decorative dashboard is required to establish the acquisition contract.

## Development boundaries

Only newly authored public code and synthetic fixtures belong in this repository. Private instrument profiles, customer captures, credentials, and GaugeLink implementation details must stay out. No software license has been selected yet; public visibility alone is not a license grant.
