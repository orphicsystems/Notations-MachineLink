"""Offline persistence tests plus optional real NET crash/retry integration."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from notation_link.declarations import unknown_runtime_declaration
from notation_link.io import json_bytes, parse_json, save_new
from notation_link.outbox import Outbox
from notation_link.runtime_cli import main
from notation_machinelink import ingest

ROOT = Path(__file__).resolve().parents[1]
AT = "2026-10-05T12:00:00Z"


class _OutboxFixture(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.path = self.root / "outbox.sqlite"
        self.box = Outbox(self.path)
        self.capture = ingest(ROOT / "examples/recorded_scale.csv", ROOT / "examples/metadata.json")

    def enqueue(self, key="test"):
        return self.box.enqueue(self.capture, idempotency_key=key, enqueued_at=AT)


class OutboxTests(_OutboxFixture):
    def test_restart_preserves_exact_sources_and_explicit_unknowns(self):
        entry = self.enqueue()
        reopened = Outbox(self.path, create=False)
        record = reopened.delivery(entry["delivery_id"])
        self.assertEqual(record["capture"], self.capture)
        self.assertEqual(record["runtime_declaration"], unknown_runtime_declaration())
        self.assertEqual(reopened.status(entry["delivery_id"])["state"], "queued")

    def test_same_key_same_evidence_is_idempotent_and_first_time_wins(self):
        first = self.enqueue()
        second = self.box.enqueue(self.capture, idempotency_key="test", enqueued_at="2026-10-06T12:00:00Z")
        self.assertEqual(first, second)
        self.assertEqual(len(self.box.status()), 1)

    def test_same_key_changed_capture_or_runtime_is_conflict(self):
        self.enqueue()
        changed = deepcopy(self.capture)
        changed["capture_id"] = "other"
        with self.assertRaisesRegex(ValueError, "different immutable evidence"):
            self.box.enqueue(changed, idempotency_key="test", enqueued_at=AT)
        declaration = unknown_runtime_declaration()
        declaration["device"]["firmware_id"] = "different"
        with self.assertRaises(ValueError):
            self.box.enqueue(self.capture, idempotency_key="test", enqueued_at=AT, runtime_declaration=declaration)
        self.assertEqual(len(self.box.status()), 1)

    def test_distinct_keys_mean_distinct_occurrences_not_content_identity(self):
        self.assertNotEqual(self.enqueue("one")["delivery_id"], self.enqueue("two")["delivery_id"])
        self.assertEqual(len(self.box.status()), 2)

    def test_concurrent_enqueue_same_key_has_one_record(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: self.enqueue(), range(12)))
        self.assertEqual(len({row["delivery_id"] for row in results}), 1)
        self.assertEqual(len(self.box.status()), 1)

    def test_capacity_refuses_without_eviction(self):
        original = self.enqueue()
        with patch("notation_link.outbox.MAX_ENTRIES", 1), self.assertRaises(ValueError):
            self.enqueue("other")
        with patch("notation_link.outbox.MAX_OUTBOX_BYTES", 1), self.assertRaises(ValueError):
            self.enqueue("other")
        self.assertEqual(self.box.status(), [original])

    def test_sql_update_and_delete_are_rejected(self):
        self.enqueue()
        with closing(sqlite3.connect(self.path)) as db, db:
            for query in ("DELETE FROM entries", "UPDATE entries SET enqueued_at='changed'"):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(query)
        self.assertEqual(len(self.box.status()), 1)

    def test_input_objects_are_detached(self):
        original = deepcopy(self.capture)
        item = self.enqueue()
        self.capture["context"]["instrument"]["id"] = "edited"
        delivered = self.box.delivery(item["delivery_id"])
        self.assertEqual(delivered["capture"], original)
        delivered["capture"]["context"]["instrument"]["id"] = "edited-again"
        self.assertEqual(self.box.delivery(item["delivery_id"])["capture"], original)

    def test_unknown_id_and_unprepared_delivery_refuse(self):
        with self.assertRaises(ValueError):
            self.box.status("unknown")
        item = self.enqueue()
        with self.assertRaisesRegex(ValueError, "prepared"):
            self.box.prepared_bytes(item["delivery_id"])

    def test_no_net_leaves_original_queued(self):
        item = self.enqueue()
        with patch.dict(sys.modules, {"ciw.data_sources": None}), self.assertRaises(ValueError):
            self.box.prepare(item["delivery_id"], dataset_id="demo", recorded_at=AT)
        self.assertEqual(self.box.status(item["delivery_id"])["state"], "queued")
        self.assertEqual(self.box.delivery(item["delivery_id"])["capture"], self.capture)

    def test_invalid_inputs_do_not_enqueue(self):
        for value in ("", False, [], None):
            with self.assertRaises(ValueError):
                self.box.enqueue(self.capture, idempotency_key=value, enqueued_at=AT)
        with self.assertRaises(ValueError):
            self.box.enqueue(self.capture, idempotency_key="ok", enqueued_at="2026-01-01")
        self.assertEqual(self.box.status(), [])

    def test_existing_non_outbox_file_is_not_adopted(self):
        path = self.root / "ordinary.json"
        path.write_bytes(b'{"keep":"original"}')
        with self.assertRaises((ValueError, sqlite3.Error)):
            Outbox(path)
        self.assertEqual(path.read_bytes(), b'{"keep":"original"}')
        missing = self.root / "missing.sqlite"
        with self.assertRaises(FileNotFoundError):
            Outbox(missing, create=False)
        self.assertFalse(missing.exists())

    def test_symlink_hardlink_and_parent_alias_refuse(self):
        alias = self.root / "alias.sqlite"
        alias.symlink_to(self.path)
        with self.assertRaises(ValueError):
            Outbox(alias)
        hardlink = self.root / "hardlink.sqlite"
        os.link(self.path, hardlink)
        with self.assertRaises(ValueError):
            Outbox(hardlink)
        directory_alias = self.root / "alias-directory"
        directory_alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            Outbox(directory_alias / "another.sqlite")

    def test_cli_enqueue_status_and_read_miss(self):
        capture = self.root / "capture.json"
        save_new(capture, self.capture)
        with patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(main(["enqueue", str(capture), "--key", "cli", "--enqueued-at", AT, "--outbox", str(self.path)]), 0)
            self.assertEqual(main(["status", "--outbox", str(self.path)]), 0)
            missing = self.root / "never-created"
            self.assertEqual(main(["status", "--outbox", str(missing)]), 2)
            self.assertFalse(missing.exists())

    def test_process_exit_discards_uncommitted_append(self):
        first = self.enqueue()
        code = """import sqlite3,sys,os
db=sqlite3.connect(sys.argv[1]); db.execute('BEGIN IMMEDIATE')
row=db.execute('SELECT * FROM entries').fetchone()
db.execute('INSERT INTO entries VALUES (?,?,?,?,?,?)', ('delivery-uncommitted','uncommitted',row[2],row[3],row[4],row[5]))
os._exit(0)
"""
        subprocess.run([sys.executable, "-c", code, str(self.path)], check=True)
        self.assertEqual(Outbox(self.path).status(), [first])


class RealNetOutboxTests(_OutboxFixture):
    @classmethod
    def setUpClass(cls):
        try:
            from ciw.session import Session
            from ciw.instruments import make_demo_run
        except ImportError as exc:
            raise unittest.SkipTest("Compatible NET unavailable for real outbox integration: " + str(exc))
        cls.Session = Session
        cls.make_demo_run = staticmethod(make_demo_run)

    def setUp(self):
        super().setUp()
        self.workspace = self.root / "net-workspace.json"
        self.Session(self.make_demo_run(), self.root / "net-initial").save_workspace(self.workspace)

    def prepared(self):
        item = self.enqueue()
        self.box.prepare(item["delivery_id"], dataset_id="synthetic-outbox", recorded_at=AT)
        return item["delivery_id"]

    def source_count(self):
        return len(self.Session.from_workspace(self.workspace, output_dir=self.root / "net-check").workbench.list_sources())

    def test_prepare_once_stable_native_bytes_across_restart(self):
        identity = self.prepared()
        before = self.box.prepared_bytes(identity)
        restarted = Outbox(self.path)
        restarted.prepare(identity, dataset_id="synthetic-outbox", recorded_at=AT)
        self.assertEqual(before, restarted.prepared_bytes(identity))
        with self.assertRaises(ValueError):
            restarted.prepare(identity, dataset_id="changed", recorded_at=AT)

    def test_ack_only_after_net_retention_and_idempotent_retry(self):
        identity = self.prepared()
        ack = self.box.synchronize(identity, workspace_path=self.workspace, received_at=AT)
        self.assertEqual(ack["status"], "acknowledged")
        self.assertEqual(self.source_count(), 1)
        again = Outbox(self.path).synchronize(identity, workspace_path=self.workspace, received_at=AT)
        self.assertEqual(ack, again)
        self.assertEqual(self.source_count(), 1)
        self.assertEqual(self.box.status(identity)["state"], "acknowledged")

    def test_crash_after_net_commit_before_sqlite_ack_recovers_once(self):
        from notation_link.gateway import NetWorkspaceGateway
        identity = self.prepared()
        original = NetWorkspaceGateway.deliver
        def committed_then_failed(client, *args, **kwargs):
            original(client, *args, **kwargs)
            raise OSError("injected process loss before ACK persistence")
        with patch.object(NetWorkspaceGateway, "deliver", committed_then_failed), self.assertRaises(OSError):
            self.box.synchronize(identity, workspace_path=self.workspace, received_at=AT)
        self.assertEqual(self.source_count(), 1)
        self.assertEqual(self.box.status(identity)["state"], "prepared")
        ack = Outbox(self.path).synchronize(identity, workspace_path=self.workspace, received_at=AT)
        self.assertEqual(ack["status"], "acknowledged")
        self.assertEqual(self.source_count(), 1)

    def test_failed_gateway_never_acknowledges_or_drops_evidence(self):
        from notation_link.gateway import NetWorkspaceGateway
        identity = self.prepared()
        prepared = self.box.prepared_bytes(identity)
        original = self.workspace.read_bytes()
        with patch.object(NetWorkspaceGateway, "deliver", side_effect=OSError("unavailable")), self.assertRaises(OSError):
            self.box.synchronize(identity, workspace_path=self.workspace, received_at=AT)
        self.assertEqual(self.box.status(identity)["state"], "prepared")
        self.assertEqual(self.box.prepared_bytes(identity), prepared)
        self.assertEqual(self.workspace.read_bytes(), original)

    def test_target_binding_cannot_silently_change(self):
        identity = self.prepared()
        self.box.synchronize(identity, workspace_path=self.workspace, received_at=AT)
        other = self.root / "other.json"
        self.Session(self.make_demo_run(), self.root / "other-initial").save_workspace(other)
        with self.assertRaisesRegex(ValueError, "different NET workspace"):
            self.box.synchronize(identity, workspace_path=other, received_at=AT)

    def test_invalid_gateway_receipt_is_not_saved(self):
        from notation_link.gateway import NetWorkspaceGateway
        identity = self.prepared()
        with patch.object(NetWorkspaceGateway, "deliver", return_value={"status": "acknowledged"}), self.assertRaises(ValueError):
            self.box.synchronize(identity, workspace_path=self.workspace, received_at=AT)
        self.assertEqual(self.box.status(identity)["state"], "prepared")

    def test_runtime_cli_prepare_sync_status(self):
        identity = self.enqueue()["delivery_id"]
        with patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(main(["prepare", "--outbox", str(self.path), "--delivery-id", identity,
                                   "--dataset-id", "demo", "--recorded-at", AT]), 0)
            self.assertEqual(main(["sync", "--outbox", str(self.path), "--delivery-id", identity,
                                   "--workspace", str(self.workspace), "--received-at", AT]), 0)
        self.assertEqual(self.source_count(), 1)

    def test_concurrent_prepare_freezes_one_native_artifact(self):
        from notation_link.net import retain_delivery
        identity = self.enqueue()["delivery_id"]
        with patch("notation_link.net.retain_delivery", wraps=retain_delivery) as retain:
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: self.box.prepare(identity, dataset_id="same", recorded_at=AT), range(8)))
        self.assertEqual(retain.call_count, 1)
        self.assertTrue(all(row == results[0] for row in results))

    def test_concurrent_sync_retries_cannot_duplicate_net_source(self):
        from notation_link.gateway import WorkspaceBusyError
        identity = self.prepared()
        def sync(_):
            try:
                return self.box.synchronize(identity, workspace_path=self.workspace, received_at=AT)
            except WorkspaceBusyError:
                return None
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(sync, range(4)))
        self.assertTrue(any(results))
        ack = self.box.synchronize(identity, workspace_path=self.workspace, received_at=AT)
        self.assertEqual(ack["status"], "acknowledged")
        self.assertEqual(self.source_count(), 1)

    def test_changed_prepared_bytes_refuse_before_workspace_mutation(self):
        identity = self.prepared()
        original = self.workspace.read_bytes()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TRIGGER immutable_prepared_UPDATE")
            db.execute("UPDATE prepared SET source_bytes=? WHERE delivery_id=?", (b'{}', identity))
        with self.assertRaises(ValueError):
            self.box.synchronize(identity, workspace_path=self.workspace, received_at=AT)
        self.assertEqual(self.workspace.read_bytes(), original)

    def test_saturated_queue_reserves_prepare_and_ack_capacity(self):
        from notation_link.outbox import _preparation_budget, ACK_RESERVE_BYTES
        capture_raw = json_bytes(self.capture)
        runtime_raw = json_bytes(unknown_runtime_declaration())
        slot = len(capture_raw) + len(runtime_raw) + _preparation_budget(capture_raw, runtime_raw) + ACK_RESERVE_BYTES
        with patch("notation_link.outbox.MAX_OUTBOX_BYTES", slot * 2):
            entries = [self.enqueue("one"), self.enqueue("two")]
            with self.assertRaises(ValueError):
                self.enqueue("third")
            for index, item in enumerate(entries):
                identity = item["delivery_id"]
                self.box.prepare(identity, dataset_id=f"capacity-{index}", recorded_at=AT)
                self.box.synchronize(identity, workspace_path=self.workspace, received_at=AT)
                self.assertEqual(self.box.status(identity)["state"], "acknowledged")
        self.assertEqual(self.source_count(), 2)

    def test_net_numeric_limits_refuse_without_coercing_queued_declarations(self):
        runtime = unknown_runtime_declaration()
        runtime["clocks"]["device"] = {"id": "unknown-quality-clock", "time_scale": "UTC",
                                            "timestamp": AT, "uncertainty_s": sys.float_info.max}
        item = self.box.enqueue(self.capture, idempotency_key="net-limit", enqueued_at=AT, runtime_declaration=runtime)
        with self.assertRaises(ValueError):
            self.box.prepare(item["delivery_id"], dataset_id="outside-net-numeric-profile", recorded_at=AT)
        self.assertEqual(self.box.status(item["delivery_id"])["state"], "queued")
        self.assertEqual(self.box.delivery(item["delivery_id"])["runtime_declaration"], runtime)


if __name__ == "__main__":
    unittest.main()
