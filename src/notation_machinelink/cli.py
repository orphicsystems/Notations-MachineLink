"""MachineLink's offline command-line entrypoint."""
import argparse
import json
from pathlib import Path

from notation_link.io import MAX_JSON_BYTES, parse_json, read_file, save_new
from notation_link.net import retain_capture
from .acquisition import ingest, validate


def main(argv=None):
    parser = argparse.ArgumentParser(prog="machinelink", description="Read recorded instrument files. No device connections or control.")
    commands = parser.add_subparsers(dest="command", required=True)
    take = commands.add_parser("ingest")
    take.add_argument("recording", type=Path)
    take.add_argument("--metadata", required=True, type=Path)
    take.add_argument("--output", required=True, type=Path)
    inspect = commands.add_parser("inspect")
    inspect.add_argument("capture", type=Path)
    net = commands.add_parser("net-export")
    net.add_argument("capture", type=Path)
    net.add_argument("--dataset-id", required=True)
    net.add_argument("--recorded-at", required=True)
    net.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "ingest":
            capture = ingest(args.recording, args.metadata)
            save_new(args.output, capture)
            result = {"status": "recorded", "output": str(args.output), "states": capture["states"]}
        else:
            capture = validate(parse_json(read_file(args.capture, MAX_JSON_BYTES)))
            if args.command == "inspect":
                result = {"capture_id": capture["capture_id"], "product": capture["product"],
                          "states": capture["states"], "observation_count": len(capture["observations"]),
                          "source_count": len(capture["sources"]), "authority": capture["authority"]}
            else:
                retained = retain_capture(capture, dataset_id=args.dataset_id, recorded_at=args.recorded_at)
                save_new(args.output, retained)
                result = {"status": "retained_by_net", "output": str(args.output)}
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(json.dumps({"status": "refused", "reason": str(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
