import base64
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from notation_link.capture import source, validate_capture
from notation_link.io import MAX_RAW_BYTES, json_bytes, local_source, parse_json, read_file, save_new
from notation_link.net import retain_capture
from notation_machinelink import ingest, validate
from notation_machinelink.cli import main

ROOT = Path(__file__).resolve().parents[1]


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.capture = ingest(ROOT / "examples/recorded_scale.csv", ROOT / "examples/metadata.json")

    def test_exact_raw_and_unknowns_survive(self):
        raw = base64.b64decode(self.capture["sources"][0]["bytes_b64"])
        self.assertEqual(raw, (ROOT / "examples/recorded_scale.csv").read_bytes())
        self.assertIsNone(self.capture["context"]["uncertainty"])
        self.assertIsNone(self.capture["context"]["calibration"])
        self.assertIsNone(self.capture["observations"][2]["value"])
        self.assertEqual(self.capture["context"]["source_kind"], "simulated")
        self.assertEqual(validate(parse_json(json_bytes(self.capture))), self.capture)

    def test_independent_unqualified_states(self):
        self.assertEqual(self.capture["states"], {"connected": False, "data_available": True,
                         "procedure_qualified": False, "physical_hardware_verified": False})
        for field in ("connected", "procedure_qualified", "physical_hardware_verified"):
            changed = deepcopy(self.capture)
            changed["states"][field] = True
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_capture(changed)

    def test_forged_observation_or_context_refuses(self):
        for field in ("value", "unit", "observed_at"):
            changed = deepcopy(self.capture)
            changed["observations"][0][field] = {"value": 45.0, "unit": "kg", "observed_at": "2026-02-01T00:00:00Z"}[field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(changed)
        changed = deepcopy(self.capture)
        changed["context"]["calibration"] = {"status": "declared"}
        with self.assertRaises(ValueError):
            validate(changed)

    def test_bad_base64_size_source_and_ids_refuse(self):
        changes = [lambda c: c["sources"][0].update(bytes_b64="???"),
                   lambda c: c["sources"][0].update(byte_count=True),
                   lambda c: c["sources"].append(deepcopy(c["sources"][0])),
                   lambda c: c["observations"][0].update(source_id="absent"),
                   lambda c: c["observations"][0].update(clock_id="different"),
                   lambda c: c["observations"][1].update(observation_id="sample-1"),
                   lambda c: c["states"].update(data_available=False),
                   lambda c: c["context"].update(calibration=False),
                   lambda c: c["context"]["clock"].pop("time_scale")]
        for change in changes:
            changed = deepcopy(self.capture)
            change(changed)
            with self.assertRaises(ValueError):
                validate_capture(changed)

    def test_bounded_input_and_raw(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "large"
            path.write_bytes(b"x" * (MAX_RAW_BYTES + 1))
            with self.assertRaises(ValueError):
                read_file(path)
            path.write_bytes(b"")
            with self.assertRaises(ValueError):
                read_file(path)
        with self.assertRaises(ValueError):
            source("x", b"", media_type="text/plain", role="test", filename="x")

    def test_json_duplicate_keys_nonfinite_and_bad_trees_refuse(self):
        for raw in (b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":1e999}', b'\xff'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_json(raw)
        with self.assertRaises(ValueError):
            json_bytes({"bad": float("nan")})

    def test_output_is_create_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "capture.json"
            save_new(path, self.capture)
            original = path.read_bytes()
            with self.assertRaises(FileExistsError):
                save_new(path, {"overwrite": True})
            self.assertEqual(path.read_bytes(), original)

    def test_source_path_escape_and_symlink_refuse(self):
        with tempfile.TemporaryDirectory() as directory:
            for path in ("../secret", "/absolute", "a\\b"):
                with self.assertRaises(ValueError):
                    local_source(directory, path)
            original = Path(directory) / "original"
            original.write_bytes(b"raw")
            alias = Path(directory) / "alias"
            try:
                alias.symlink_to(original)
            except OSError:
                self.skipTest("Symlinks not available")
            with self.assertRaises(ValueError):
                local_source(directory, "alias")
            with self.assertRaises(ValueError):
                read_file(alias)

    def test_cli_ingest_inspect_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory, patch("sys.stdout", new_callable=io.StringIO):
            path = Path(directory) / "capture.json"
            args = ["ingest", str(ROOT / "examples/recorded_scale.csv"), "--metadata",
                    str(ROOT / "examples/metadata.json"), "--output", str(path)]
            self.assertEqual(main(args), 0)
            self.assertEqual(main(["inspect", str(path)]), 0)
            self.assertEqual(main(args), 2)

    def test_net_calls_real_authority_surface_only(self):
        # A contract double checks the interface, not NET correctness/integration.
        import sys
        import types
        calls = []
        control = types.ModuleType("ciw.control_contracts")
        data = types.ModuleType("ciw.data_sources")
        def artifact(payload, **kwargs):
            calls.append(("artifact", payload, kwargs))
            return {"artifact": "opaque-net-owned", **kwargs}
        control.artifact = artifact
        control.validate_artifact = lambda native, payload: calls.append(("validate", native, payload))
        data.retain_record = lambda native, **kw: {"native": native, "arguments": kw}
        with patch.dict(sys.modules, {"ciw": types.ModuleType("ciw"), "ciw.control_contracts": control, "ciw.data_sources": data}):
            result = retain_capture(self.capture, dataset_id="demo", recorded_at="2026-01-01T12:01:00Z")
        self.assertEqual(calls[0][1], json_bytes(self.capture))
        self.assertEqual(calls[1][0], "validate")
        self.assertEqual(result["arguments"]["data_family"], "artifact")
        self.assertEqual(result["native"]["metadata"]["link_capture"], self.capture)
        self.assertNotIn("sha256", self.capture)


class RecordingRefusals(unittest.TestCase):
    def test_malformed_and_missing_values(self):
        header = "observed_at,channel,value,unit,status\n"
        rows = ["2026-01-01,mass,1,g,ok\n", "2026-01-01T00:00:00Z,mass,nan,g,ok\n",
                "2026-01-01T00:00:00Z,mass,1,g,overload\n", "2026-01-01T00:00:00Z,mass,,g,ok\n",
                "2026-01-01T00:00:00Z,mass,1,g,unknown\n", "2026-01-01T00:00:00Z,mass,1,g\n", ""]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.csv"
            for row in rows:
                path.write_text(header + row)
                with self.subTest(row=row), self.assertRaises(ValueError):
                    ingest(path, ROOT / "examples/metadata.json")


if __name__ == "__main__":
    unittest.main()
