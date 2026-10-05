# Offline runtime slice 0.2.0

This increment adds a shared recorded-data outbox and a local NET workspace gateway. MachineLink, ThermalLink, and FieldLink keep their existing domain adapters and `notation.link.capture.v1` records. The common runtime transports those immutable records; it does not replace their parsers or NET's evidence/workspace APIs.

## Lifecycle and guarantees

1. `enqueue` commits the complete capture and an explicit [runtime declaration](runtime-declarations.md) to SQLite. The caller supplies an idempotency key. Repeating the same key with the same capture/declaration returns the first entry; changing either is a conflict. The first enqueue timestamp is retained. A different key means a distinct acquisition occurrence, even if the content happens to match.
2. `prepare` asks installed NET to create, validate, and retain an artifact over the delivery envelope. The result is committed locally once. Its dataset identity, retention timestamp, and exact serialized bytes cannot change on retry. NET supplies content identities; Link's random delivery labels and caller keys are local transaction identifiers, not hashes or scientific evidence identities.
3. `sync` binds that entry to one existing local NET workspace and delivers the frozen bytes through NET's `Workbench.add_source`. The gateway stages a complete workspace using NET, checks that existing evidence and unrelated state survive, reopens it, fsyncs it, atomically replaces the workspace, fsyncs its directory, and reopens the committed source before returning an ACK.
4. Only that verified gateway receipt is committed as `acknowledged`. No manual or network ACK-import API exists. A crash after the NET write but before local ACK storage is recovered by retrying the same prepared bytes. The gateway recognizes the exact existing source instead of duplicating it. Reuse of a delivery ID with different bytes is refused.

Queue states are `queued`, `prepared`, and `acknowledged`. They describe delivery, never physical connection or procedure qualification. The retained capture still reports disconnected, physically unverified, and unqualified. A saved ACK is historical evidence of local persistence and readback at its declared receive time; it is not continuous monitoring of later edits or availability.

## Run it

Install this repository with Python 3.11+ and create a capture using its product adapter. NET is optional for enqueue/status and required for prepare/sync. Use a compatible NET installation exposing the pinned public interfaces described in [NET handoff](net-handoff.md).

```sh
python -m pip install .
machinelink ingest examples/recorded_scale.csv --metadata examples/metadata.json --output output/capture.json
link-runtime enqueue output/capture.json --outbox output/outbox.sqlite --key synthetic-scale-run-001 --runtime examples/runtime.json --enqueued-at 2026-10-05T12:00:00Z
link-runtime status --outbox output/outbox.sqlite
```

Copy the returned `delivery_id` into the following commands. `workspace.json` must already be an independently valid NET workspace dedicated to this offline gateway.

```sh
link-runtime prepare --outbox output/outbox.sqlite --delivery-id DELIVERY_ID --dataset-id synthetic-scale-run-001 --recorded-at 2026-10-05T12:00:01Z
link-runtime sync --outbox output/outbox.sqlite --delivery-id DELIVERY_ID --workspace workspace.json --received-at 2026-10-05T12:00:02Z
```

Omit `--runtime` to retain an explicitly unknown identity/clock declaration. Unknown device firmware, calibration, uncertainty, or proof does not prevent raw capture retention. `enqueued_at`, declared capture/observation times, NET artifact creation time, `recorded_at`, and gateway `received_at` remain distinct; the runtime does not silently convert or synchronize clocks.

To create an entirely synthetic NET workspace for development with compatible NET installed:

```python
from pathlib import Path
from ciw.instruments import make_demo_run
from ciw.session import Session
Session(make_demo_run(), Path("output/net-demo")).save_workspace(Path("workspace.json"))
```

Run that only at a new development destination. It creates synthetic NET recording data; it does not connect equipment.

## Storage and concurrency boundary

- The queue is append-only at the application/SQLite-trigger level. It keeps captures, declarations, prepared bytes, target bindings, and receipts. There is no deletion, eviction, or compaction API in this version.
- Limits are 256 entries and a 64 MiB combined encoded-payload/reservation budget. Filesystem/SQLite overhead is additional. Each queued entry reserves preparation headroom (at least 256 KiB, scaled with the capture and capped at the 8 MiB prepared-envelope limit) plus 32 KiB for its eventual ACK. Preparation consumes that reservation. Filling the queue cannot consume space already reserved for accepted entries to prepare and acknowledge. Inputs retain the existing capture byte limits. A NET envelope larger than its entry’s declared preparation budget refuses without dropping the queued capture. NET also has its own native numeric, text, and nesting limits. A syntactically valid Link declaration can therefore be retained offline yet refused by NET, for example an uncertainty above NET’s 1e150 magnitude bound; the original is never coerced to make it pass.
- SQLite WAL and `synchronous=FULL` protect committed queue state on filesystems honoring SQLite locking and fsync. These are software durability semantics, not tested power-loss certification for a physical gateway.
- NET gateway synchronization currently requires POSIX `flock`, no-follow opens, atomic rename, and directory fsync on a trusted local filesystem. Network/shared filesystems and Windows gateway synchronization are not implemented.
- The NET workspace must be used exclusively by this offline gateway. Existing interactive NET writers do not honor its lock. A snapshot check detects observed intervening changes, but cannot make uncooperative concurrent writers safe. Concurrent participating gateway writers fail closed and can retry.
- Workspaces must be owner-created regular files with one hard link and no symlink path components or extended attributes. Existing ordinary modes are preserved. The gateway refuses a NET save that would discard view settings, unknown fields, or unrelated evidence.
- Original capture files are read-only inputs. NET-derived reopen files are isolated in temporary directories; existing recordings/results are not overwritten.
- A target is bound before the first delivery attempt and cannot silently change afterward. Retry the same target after a recoverable failure. A deliberate delivery to another workspace needs a new queue occurrence and caller key.

The queue is not an authenticity service or a tamper-proof store. Its owner controls local files. NET validates the native content identities; authentication, signed firmware, secure update, remote authorization, and key management remain unimplemented.

## Verification scope

Tests exercise restarts, transaction rollback after process exit, concurrent enqueue/prepare/sync, unchanged retry bytes, target conflicts, capacity refusal, append-only guards, malformed receipts, actual NET retained-source reopening, and failures before and after workspace commit. Real-NET classes explicitly skip when that optional dependency is absent; the separate integration CI job requires it.

This increment implements no live transport, firmware/gateware, electrical interface, device update, calibration change, machine control, model training, telemetry, external upload, or permissioned data-sharing service. Customer custody is local by default. A future sharing-class label must never substitute for explicit authorization of a bounded contribution and destination.
