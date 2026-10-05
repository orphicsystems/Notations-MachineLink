"""Filesystem checks always run; NET integration is explicitly optional.

Run against an installed compatible NET build (or its src on PYTHONPATH).
Failure injection wraps real NET APIs; it is not hardware qualification.
"""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from notation_link import gateway
from notation_link.gateway import GatewayError, NetWorkspaceGateway, WorkspaceBusyError
from notation_link.io import json_bytes
from notation_link.declarations import unknown_runtime_declaration

ROOT = Path(__file__).resolve().parents[1]
AT = "2026-10-05T23:00:00Z"


@unittest.skipUnless(os.name == "posix", "Gateway requires POSIX local filesystem semantics")
class GatewayFilesystemTests(unittest.TestCase):
    def test_missing_directory_symlink_and_hardlink_workspaces_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "workspace.json"
            original.write_bytes(b"{}")
            with self.assertRaises(FileNotFoundError):
                NetWorkspaceGateway(root / "absent.json")
            with self.assertRaises(GatewayError):
                NetWorkspaceGateway(root)
            alias = root / "alias.json"
            alias.symlink_to(original)
            with self.assertRaises(GatewayError):
                NetWorkspaceGateway(alias)
            directory_alias = root / "alias-directory"
            directory_alias.symlink_to(root, target_is_directory=True)
            with self.assertRaises(GatewayError):
                NetWorkspaceGateway(directory_alias / original.name)
            hardlink = root / "hardlink.json"
            os.link(original, hardlink)
            with self.assertRaises(GatewayError):
                NetWorkspaceGateway(hardlink)

    def test_parent_traversal_and_fifo_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "workspace.json").write_bytes(b"{}")
            (root / "child").mkdir()
            with self.assertRaises(GatewayError):
                NetWorkspaceGateway(root / "child/../workspace.json")
            fifo = root / "pipe"
            os.mkfifo(fifo)
            with self.assertRaises(GatewayError):
                NetWorkspaceGateway(fifo)

    def test_unavailable_net_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            path.write_bytes(b"{}")
            client = NetWorkspaceGateway(path)
            with patch.dict(sys.modules, {"ciw.session": None}):
                with self.assertRaisesRegex(GatewayError, "NET workspace ingress is unavailable"):
                    client.deliver(b"{}", delivery_id="one", received_at=AT)
            self.assertEqual(path.read_bytes(), b"{}")

    @unittest.skipUnless(hasattr(os, "setxattr"), "Extended attributes unavailable")
    def test_extended_attributes_refused_instead_of_lost(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            path.write_bytes(b"{}")
            try:
                os.setxattr(path, "user.link-test", b"preserve")
            except OSError as exc:
                self.skipTest("Filesystem cannot set test extended attribute: " + str(exc))
            with self.assertRaisesRegex(GatewayError, "extended attributes"):
                NetWorkspaceGateway(path)
            self.assertEqual(os.getxattr(path, "user.link-test"), b"preserve")

    def test_same_process_lock_and_persistent_lock_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            path.write_bytes(b"{}")
            with gateway._locked(path):
                with self.assertRaises(WorkspaceBusyError):
                    with gateway._locked(path):
                        self.fail("Concurrent writer was admitted")
            self.assertTrue(path.with_name(path.name + ".link-gateway.lock").is_file())
            with gateway._locked(path):
                pass

    def test_cross_process_lock_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            path.write_bytes(b"{}")
            lock_path = path.with_name(path.name + ".link-gateway.lock")
            code = ("import fcntl,sys; "
                    "f=open(sys.argv[1],'a'); fcntl.flock(f,fcntl.LOCK_EX); "
                    "print('locked',flush=True); sys.stdin.read()")
            with subprocess.Popen([sys.executable, "-c", code, str(lock_path)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
                try:
                    self.assertEqual(process.stdout.readline().strip(), "locked")
                    with self.assertRaises(WorkspaceBusyError):
                        with gateway._locked(path):
                            self.fail("Concurrent process was admitted")
                finally:
                    process.communicate(timeout=5)

    def test_lock_symlink_refused_without_touching_target(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            path.write_bytes(b"{}")
            lock_path = path.with_name(path.name + ".link-gateway.lock")
            lock_path.symlink_to(path)
            with self.assertRaises(OSError):
                with gateway._locked(path):
                    self.fail("Symlink lock was admitted")
            self.assertEqual(path.read_bytes(), b"{}")


@unittest.skipUnless(os.name == "posix", "Gateway requires POSIX local filesystem semantics")
class RealNetGatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from ciw.session import Session
            from ciw.instruments import make_demo_run
            from ciw.control_contracts import artifact
            from ciw.data_sources import retain_record, native_record
        except ImportError as exc:
            raise unittest.SkipTest("Real NET integration unavailable; add compatible NET src to PYTHONPATH: " + str(exc))
        cls.Session = Session
        cls.make_demo_run = staticmethod(make_demo_run)
        cls.artifact = staticmethod(artifact)
        cls.retain_record = staticmethod(retain_record)
        cls.native_record = staticmethod(native_record)

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.workspace = self.root / "workspace.json"
        self.Session(self.make_demo_run(), self.root / "initial").save_workspace(self.workspace)
        self.before = self.workspace.read_bytes()
        self.client = NetWorkspaceGateway(self.workspace)
        self.raw = self.prepare("delivery-one")

    def prepare(self, identity, *, changed=False, wrong_payload=False, invalid_runtime=False):
        from notation_machinelink import ingest
        capture = ingest(ROOT / "examples/recorded_scale.csv", ROOT / "examples/metadata.json")
        delivery = {"schema": "notation.link.delivery.v1", "delivery_id": identity,
                    "capture": capture, "runtime_declaration": unknown_runtime_declaration(),
                    "enqueued_at": AT}
        if changed:
            delivery["runtime_declaration"]["device"]["firmware_id"] = "different-runtime"
        if invalid_runtime:
            delivery["runtime_declaration"]["permissions"] = ["CONTROL"]
        native = self.artifact(b"unrelated" if wrong_payload else json_bytes(delivery),
                               media_type="application/vnd.notation.link.delivery+json",
                               producer="notation-link-core/0.1.0", experiment_id=identity,
                               metadata={"link_delivery": delivery})
        source = self.retain_record(native, dataset_id=identity, revision=1, parent_source_id=None,
                                    recorded_at=AT, data_family="artifact")
        return json_bytes(source)

    def deliver(self, raw=None, identity="delivery-one"):
        return self.client.deliver(self.raw if raw is None else raw, delivery_id=identity, received_at=AT)

    def reopen(self):
        return self.Session.from_workspace(self.workspace, output_dir=self.root / "inspection")

    def test_ack_comes_from_real_reopened_net_and_keeps_original_capture(self):
        ack = self.deliver()
        self.assertEqual(ack["schema"], "notation.link.ack.v1")
        self.assertEqual(ack["status"], "acknowledged")
        retained = self.reopen().workbench.get_source(ack["workbench_source_id"])
        self.assertEqual(base64.b64decode(retained["bytes_b64"]), self.raw)
        self.assertEqual(ack["data_source_id"], json.loads(self.raw)["source_id"])
        self.assertNotEqual(ack["workbench_source_id"], ack["data_source_id"])
        self.assertTrue(ack["workbench_source_id"].startswith("source:sha256:"))
        for field in ("physical_validation", "state_admission", "hardware_actuation"):
            self.assertEqual(ack[field], "not_performed")
        capture = self.native_record(retained)["metadata"]["link_delivery"]["capture"]
        self.assertIsNone(capture["context"]["calibration"])
        self.assertIsNone(capture["context"]["uncertainty"])
        self.assertEqual(base64.b64decode(capture["sources"][0]["bytes_b64"]),
                         (ROOT / "examples/recorded_scale.csv").read_bytes())
        original = json.loads(self.before)
        after = json.loads(self.workspace.read_bytes())
        for field in ("run", "selection", "results", "view_settings"):
            self.assertEqual(after[field], original[field])
        self.assertEqual(sorted(path.name for path in self.root.iterdir()),
                         ["initial", "inspection", "workspace.json", "workspace.json.link-gateway.lock"])

    def test_exact_retry_no_duplicate_and_no_workspace_rewrite(self):
        first = self.deliver()
        saved = self.workspace.read_bytes()
        second = self.deliver()
        self.assertEqual(first, second)
        self.assertEqual(self.workspace.read_bytes(), saved)
        self.assertEqual(len(self.reopen().workbench.list_sources()), 1)

    def test_workspace_mode_is_preserved(self):
        self.workspace.chmod(0o640)
        self.deliver()
        self.assertEqual(self.workspace.stat().st_mode & 0o777, 0o640)

    def test_second_delivery_preserves_first(self):
        first = self.deliver()
        second = self.deliver(self.prepare("delivery-two"), "delivery-two")
        reopened = self.reopen()
        self.assertEqual(len(reopened.workbench.list_sources()), 2)
        self.assertEqual(base64.b64decode(reopened.workbench.get_source(first["workbench_source_id"])["bytes_b64"]), self.raw)
        self.assertNotEqual(first["workbench_source_id"], second["workbench_source_id"])

    def test_same_delivery_different_source_or_whitespace_refuses(self):
        self.deliver()
        saved = self.workspace.read_bytes()
        for raw in (self.prepare("delivery-one", changed=True), self.raw + b" "):
            with self.subTest(raw_length=len(raw)), self.assertRaisesRegex(GatewayError, "different prepared bytes"):
                self.deliver(raw)
            self.assertEqual(self.workspace.read_bytes(), saved)

    def test_mismatched_id_corrupt_source_and_payload_refuse_without_write(self):
        with self.assertRaisesRegex(GatewayError, "bind this Link delivery ID"):
            self.deliver(identity="different")
        corrupt = json.loads(self.raw)
        corrupt["source_id"] = "sha256:" + "0" * 64
        for raw in (json_bytes(corrupt), self.prepare("delivery-one", wrong_payload=True)):
            with self.assertRaises(ValueError):
                self.deliver(raw)
        self.assertEqual(self.workspace.read_bytes(), self.before)

    def test_direct_gateway_cannot_bypass_read_only_runtime_contract(self):
        with self.assertRaisesRegex(ValueError, "recorded-data READ only"):
            self.deliver(self.prepare("delivery-one", invalid_runtime=True))
        self.assertEqual(self.workspace.read_bytes(), self.before)

    def test_unknown_fields_and_view_settings_are_not_discarded(self):
        for key, value in (("view_settings", {"zoom": 2}), ("future_extension", {"keep": True})):
            original = json.loads(self.before)
            original[key] = value
            encoded = json.dumps(original).encode()
            self.workspace.write_bytes(encoded)
            with self.subTest(key=key), self.assertRaisesRegex(GatewayError, "unrelated workspace fields"):
                self.deliver()
            self.assertEqual(self.workspace.read_bytes(), encoded)

    def test_replace_failure_keeps_original_and_retry_succeeds(self):
        actual_replace = os.replace
        def fail_target(source, target, *args, **kwargs):
            if Path(target) == self.workspace:
                raise OSError("injected replace failure")
            return actual_replace(source, target, *args, **kwargs)
        with patch.object(gateway.os, "replace", side_effect=fail_target):
            with self.assertRaisesRegex(OSError, "injected replace failure"):
                self.deliver()
        self.assertEqual(self.workspace.read_bytes(), self.before)
        self.assertEqual(self.deliver()["status"], "acknowledged")

    def test_commit_before_ack_failure_retries_without_duplicate(self):
        durable = gateway._durable
        def fail_after_commit(path):
            if Path(path) == self.workspace:
                raise OSError("injected directory fsync failure after commit")
            return durable(path)
        with patch.object(gateway, "_durable", side_effect=fail_after_commit):
            with self.assertRaisesRegex(OSError, "after commit"):
                self.deliver()
        committed = self.workspace.read_bytes()
        self.assertNotEqual(committed, self.before)
        self.assertEqual(self.deliver()["status"], "acknowledged")
        self.assertEqual(self.workspace.read_bytes(), committed)
        self.assertEqual(len(self.reopen().workbench.list_sources()), 1)

    def test_failed_actual_workspace_reopen_is_not_acknowledged(self):
        original = self.Session.from_workspace
        def fail_final(path, output_dir=None):
            if Path(path) == self.workspace:
                raise ValueError("injected final reopen failure")
            return original(path, output_dir=output_dir)
        with patch.object(self.Session, "from_workspace", side_effect=fail_final):
            with self.assertRaisesRegex(ValueError, "final reopen"):
                self.deliver()
        self.assertEqual(self.deliver()["status"], "acknowledged")
        self.assertEqual(len(self.reopen().workbench.list_sources()), 1)

    def test_intervening_outside_writer_is_detected_without_overwrite(self):
        save = self.Session.save_workspace
        replacement = self.before + b"\n"
        def outside_write(session, path):
            result = save(session, path)
            self.workspace.write_bytes(replacement)
            return result
        with patch.object(self.Session, "save_workspace", new=outside_write):
            with self.assertRaisesRegex(GatewayError, "changed during delivery"):
                self.deliver()
        self.assertEqual(self.workspace.read_bytes(), replacement)

    def test_workspace_replaced_by_symlink_after_construction_refuses(self):
        original = self.root / "original.json"
        self.workspace.rename(original)
        self.workspace.symlink_to(original)
        with self.assertRaises(GatewayError):
            self.deliver()
        self.assertEqual(original.read_bytes(), self.before)


if __name__ == "__main__":
    unittest.main()
