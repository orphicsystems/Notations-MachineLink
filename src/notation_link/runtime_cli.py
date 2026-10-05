"""Recorded-data queue and local NET synchronization; no hardware operations."""
from __future__ import annotations

import argparse
import json
import sqlite3

from .io import MAX_JSON_BYTES, parse_json, read_file
from .outbox import Outbox


def main(argv=None):
    parser = argparse.ArgumentParser(prog="link-runtime", description="Durable local recorded-data delivery to an exclusive NET workspace.")
    commands = parser.add_subparsers(dest="command", required=True)
    enqueue = commands.add_parser("enqueue")
    enqueue.add_argument("capture")
    enqueue.add_argument("--key", required=True, help="Caller-owned idempotency key; changed evidence with the same key refuses")
    enqueue.add_argument("--runtime", help="Optional unverified identity/clock declarations; omitted values remain unknown")
    enqueue.add_argument("--enqueued-at", required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--delivery-id", required=True)
    prepare.add_argument("--dataset-id", required=True)
    prepare.add_argument("--recorded-at", required=True)
    sync = commands.add_parser("sync")
    sync.add_argument("--delivery-id", required=True)
    sync.add_argument("--workspace", required=True, help="Existing NET workspace exclusively owned by this offline gateway")
    sync.add_argument("--received-at", required=True)
    status = commands.add_parser("status")
    status.add_argument("--delivery-id")
    for command in (enqueue, prepare, sync, status):
        command.add_argument("--outbox", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "enqueue":
            capture = parse_json(read_file(args.capture, MAX_JSON_BYTES))
            declaration = parse_json(read_file(args.runtime)) if args.runtime else None
            result = Outbox(args.outbox).enqueue(capture, idempotency_key=args.key,
                       enqueued_at=args.enqueued_at, runtime_declaration=declaration)
        elif args.command == "prepare":
            result = Outbox(args.outbox, create=False).prepare(args.delivery_id, dataset_id=args.dataset_id, recorded_at=args.recorded_at)
        elif args.command == "sync":
            result = Outbox(args.outbox, create=False).synchronize(args.delivery_id, workspace_path=args.workspace, received_at=args.received_at)
        else:
            result = Outbox(args.outbox, create=False).status(args.delivery_id)
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    except (ValueError, OSError, TypeError, KeyError, OverflowError, sqlite3.Error) as exc:
        print(json.dumps({"status": "refused", "reason": str(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
