"""Optional real, public sibling-adapter interoperability against the shared runtime.

Set LINK_THERMAL_EXAMPLE and LINK_FIELD_EXAMPLE to their synthetic manifest
paths and install those adapters without replacing the selected shared SDK.
"""
import os
from pathlib import Path
import tempfile
import unittest

from notation_link.outbox import Outbox


class FamilyRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.environ.get("LINK_THERMAL_EXAMPLE") or not os.environ.get("LINK_FIELD_EXAMPLE"):
            raise unittest.SkipTest("Public sibling adapters/fixtures were not selected for this run")
        try:
            from ciw.session import Session
            from ciw.instruments import make_demo_run
            from ciw.data_sources import native_record
            from notation_machinelink import ingest as machine
            from notation_thermallink.adapter import ingest_manifest as thermal
            from notation_fieldlink import ingest as field
        except ImportError as exc:
            raise RuntimeError("Selected family integration requires the installed public adapters and NET") from exc
        cls.Session = Session
        cls.make_demo_run = staticmethod(make_demo_run)
        cls.native_record = staticmethod(native_record)
        root = Path(__file__).resolve().parents[1]
        cls.captures = [machine(root / "examples/recorded_scale.csv", root / "examples/metadata.json"),
                        thermal(Path(os.environ["LINK_THERMAL_EXAMPLE"])),
                        field(Path(os.environ["LINK_FIELD_EXAMPLE"]))]

    def test_all_public_products_share_one_queue_gateway_and_net_workspace(self):
        at = "2026-10-05T12:00:00Z"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = root / "family.json"
            self.Session(self.make_demo_run(), root / "initial").save_workspace(workspace)
            outbox = Outbox(root / "family.sqlite")
            pairs = []
            for capture in self.captures:
                item = outbox.enqueue(capture, idempotency_key=capture["product"], enqueued_at=at)
                identity = item["delivery_id"]
                outbox.prepare(identity, dataset_id="synthetic-" + capture["product"], recorded_at=at)
                ack = outbox.synchronize(identity, workspace_path=workspace, received_at=at)
                pairs.append((capture, ack))
            reopened = self.Session.from_workspace(workspace, output_dir=root / "checked")
            self.assertEqual(len(reopened.workbench.list_sources()), 3)
            for capture, ack in pairs:
                retained = reopened.workbench.get_source(ack["workbench_source_id"])
                delivery = self.native_record(retained)["metadata"]["link_delivery"]
                self.assertEqual(delivery["capture"], capture)
                self.assertEqual(delivery["runtime_declaration"]["verification"], "UNVERIFIED")
                self.assertIsNone(delivery["runtime_declaration"]["device"]["device_id"])
                self.assertEqual(delivery["capture"]["context"]["source_kind"], "simulated")
                self.assertFalse(delivery["capture"]["states"]["procedure_qualified"])
                again = outbox.enqueue(capture, idempotency_key=capture["product"], enqueued_at=at)
                self.assertEqual(again["delivery_id"], ack["delivery_id"])
                self.assertEqual(outbox.synchronize(ack["delivery_id"], workspace_path=workspace, received_at=at), ack)
            final = self.Session.from_workspace(workspace, output_dir=root / "final")
            self.assertEqual(len(final.workbench.list_sources()), 3)
