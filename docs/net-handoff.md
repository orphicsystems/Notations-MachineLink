# Optional NET handoff

MachineLink runs offline without NET. `machinelink net-export` requires an independently installed, compatible NET build exposing these public functions:

- `ciw.control_contracts.artifact(payload, media_type=..., producer=..., experiment_id=..., metadata=...)`
- `ciw.control_contracts.validate_artifact(native, payload)`
- `ciw.data_sources.retain_record(native, dataset_id=..., revision=..., parent_source_id=..., recorded_at=..., data_family="artifact")`

Interface reference: [NET commit bbbfd9b](https://github.com/atomtrapping/Notations-Engineering-Terminal/commit/bbbfd9b01c1f398ff4513330c8d858d2fbb0a241), on [draft PR 200](https://github.com/atomtrapping/Notations-Engineering-Terminal/pull/200). This was a draft integration dependency when the Link prototype was authored. Main-only installs without `data_sources` are intentionally refused. NET remains a separate project with its own license and installation requirements; none of its implementation is copied here.

The shared adapter asks NET to create and validate an artifact over `notation_link.io.json_bytes(capture)`. The native artifact's `metadata.link_capture` retains the complete acquisition envelope including original source bytes. Its payload can be reconstructed using that exact serialization. NET then retains the native artifact and supplies its own identities. Link does not create competing hashes, storage, source authentication, proof authority, or state admission.

```sh
machinelink net-export output/capture.json \
  --dataset-id synthetic-scale-run \
  --recorded-at 2026-01-01T12:01:00Z \
  --output output/net-source.json
```

`recorded_at` identifies retention time, not instrument acquisition time. Successful retention establishes a checked artifact contract, not physical validation, traceable calibration, acceptance, or safe equipment control.

Tests include a small interface double for fail-fast API behavior. A separately recorded real-NET smoke check is needed to claim compatibility with a particular NET build; the core test suite alone is not such evidence.

## Verified integration checkpoint

The first-build validation ran against the exact public NET commit above. A synthetic MachineLink capture was retained by the real NET functions, reopened with `native_record`, compared with the original capture, and checked by `validate_artifact` against the reconstructed payload. The result reported `native_contract_checked`, `physical_validation=not_performed`, and `state_admission=not_performed`. This source-level integration checkpoint does not test a device or promise compatibility with every NET installation.
