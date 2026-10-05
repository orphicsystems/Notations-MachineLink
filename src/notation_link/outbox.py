"""Bounded durable local delivery queue. NET owns every evidence identity.

SQLite stores acquisition records and delivery state, not a second scientific
workspace. Entry, prepared payload, target binding, and acknowledgement are
append-only. Acknowledgement is produced only by the bundled NET file gateway.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import stat
import uuid

from .capture import exact_keys, text, timestamp, validate_capture
from .declarations import unknown_runtime_declaration, validate_runtime_declaration
from .io import MAX_JSON_BYTES, json_bytes, parse_json

APPLICATION_ID = 0x4C494E4B
MAX_ENTRIES = 256
MAX_OUTBOX_BYTES = 64 * 1024 * 1024
ACK_RESERVE_BYTES = 32 * 1024
FORMAT_VERSION = 2


def _preparation_budget(capture_raw, runtime_raw):
    # NET retains both its native record and exact original native JSON bytes.
    # Reserve a bounded delivery budget before accepting an offline record.
    # The profile is generous for metadata expansion, but never promises that
    # syntactically valid input satisfies NET's separate native contract.
    return min(MAX_JSON_BYTES, max(256 * 1024, 6 * (len(capture_raw) + len(runtime_raw)) + 64 * 1024))


class Outbox:
    """Crash-recoverable, append-only offline queue on a local filesystem.

    WAL and synchronous=FULL are used for committed records. Storage must honor
    SQLite locking/fsync; network filesystems and hostile shared directories are
    outside this profile. No automatic deletion or capacity eviction occurs.
    """

    def __init__(self, path, *, create=True):
        self.path = Path(path).absolute()
        self._check_path()
        if not create and not self.path.exists():
            raise FileNotFoundError("Outbox does not exist")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        created = False
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(fd)
            created = True
        except FileExistsError:
            if not stat.S_ISREG(self.path.stat().st_mode):
                raise ValueError("Outbox must be a regular SQLite file")
        try:
            with self._connection(check_format=not created) as db:
                if created:
                    db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                    db.execute(f"PRAGMA user_version={FORMAT_VERSION}")
                    db.executescript("""
                        CREATE TABLE entries (
                            delivery_id TEXT PRIMARY KEY, idempotency_key TEXT UNIQUE NOT NULL,
                            enqueued_at TEXT NOT NULL, capture_json BLOB NOT NULL, runtime_json BLOB NOT NULL,
                            prepared_budget_bytes INTEGER NOT NULL);
                        CREATE TABLE prepared (
                            delivery_id TEXT PRIMARY KEY REFERENCES entries(delivery_id),
                            dataset_id TEXT NOT NULL, recorded_at TEXT NOT NULL, source_bytes BLOB NOT NULL);
                        CREATE TABLE targets (
                            delivery_id TEXT PRIMARY KEY REFERENCES entries(delivery_id), workspace_path TEXT NOT NULL);
                        CREATE TABLE acknowledgements (
                            delivery_id TEXT PRIMARY KEY REFERENCES entries(delivery_id), receipt_json BLOB NOT NULL);
                    """)
                    for table in ("entries", "prepared", "targets", "acknowledgements"):
                        for action in ("UPDATE", "DELETE"):
                            db.execute(f"CREATE TRIGGER immutable_{table}_{action} BEFORE {action} ON {table} "
                                       "BEGIN SELECT RAISE(ABORT, 'Outbox records are immutable'); END")
            if created and hasattr(os, "O_DIRECTORY"):
                directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        except sqlite3.Error as exc:
            raise ValueError("Outbox is not a valid supported queue") from exc

    def _check_path(self):
        if ".." in self.path.parts:
            raise ValueError("Outbox paths cannot contain parent traversal")
        for path in (*reversed(self.path.parents), self.path):
            if path.is_symlink():
                raise ValueError("Outbox path cannot include symbolic links")
        if self.path.exists() and self.path.stat().st_nlink != 1:
            raise ValueError("Outbox must have one filesystem link")

    @contextmanager
    def _connection(self, *, check_format=True):
        self._check_path()
        db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            if check_format:
                if db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID or db.execute("PRAGMA user_version").fetchone()[0] != FORMAT_VERSION:
                    raise ValueError("File is not a supported Link outbox")
                tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if tables != {"entries", "prepared", "targets", "acknowledgements"}:
                    raise ValueError("Outbox schema is incomplete or unsupported")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()

    @contextmanager
    def _transaction(self):
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @staticmethod
    def _capacity(db, additional, *, release_ack_reserve=False, release_preparation=0):
        used = db.execute("""SELECT
            coalesce((SELECT sum(length(capture_json)+length(runtime_json)) FROM entries),0) +
            coalesce((SELECT sum(length(source_bytes)) FROM prepared),0) +
            coalesce((SELECT sum(length(receipt_json)) FROM acknowledgements),0)""").fetchone()[0]
        outstanding = db.execute("SELECT count(*) FROM entries WHERE delivery_id NOT IN (SELECT delivery_id FROM acknowledgements)").fetchone()[0]
        preparation = db.execute("SELECT coalesce(sum(prepared_budget_bytes),0) FROM entries WHERE delivery_id NOT IN (SELECT delivery_id FROM prepared)").fetchone()[0]
        reserved = preparation - release_preparation + (outstanding - int(release_ack_reserve)) * ACK_RESERVE_BYTES
        if used + reserved + additional > MAX_OUTBOX_BYTES:
            raise ValueError("Outbox payload capacity exceeded; originals are not evicted")

    @staticmethod
    def _entry(db, delivery_id):
        text(delivery_id, "delivery identity")
        row = db.execute("SELECT * FROM entries WHERE delivery_id=?", (delivery_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown delivery identity")
        capture = parse_json(row["capture_json"])
        declaration = parse_json(row["runtime_json"])
        timestamp(row["enqueued_at"])
        validate_capture(capture)
        validate_runtime_declaration(declaration)
        if json_bytes(capture) != row["capture_json"] or json_bytes(declaration) != row["runtime_json"]:
            raise ValueError("Stored acquisition encoding has changed")
        return {"schema": "notation.link.delivery.v1", "delivery_id": row["delivery_id"],
                "enqueued_at": row["enqueued_at"], "capture": capture, "runtime_declaration": declaration}

    def enqueue(self, capture, *, idempotency_key, enqueued_at, runtime_declaration=None):
        """Commit once; the same key with changed evidence is an explicit conflict."""
        validate_capture(capture)
        text(idempotency_key, "idempotency key")
        timestamp(enqueued_at)
        declaration = unknown_runtime_declaration() if runtime_declaration is None else runtime_declaration
        validate_runtime_declaration(declaration)
        capture_raw, declaration_raw = json_bytes(capture), json_bytes(declaration)
        prepared_budget = _preparation_budget(capture_raw, declaration_raw)
        with self._transaction() as db:
            prior = db.execute("SELECT * FROM entries WHERE idempotency_key=?", (idempotency_key,)).fetchone()
            if prior is not None:
                if prior["capture_json"] != capture_raw or prior["runtime_json"] != declaration_raw:
                    raise ValueError("Idempotency key already names different immutable evidence")
                return self._summary(db, prior["delivery_id"])
            if db.execute("SELECT count(*) FROM entries").fetchone()[0] >= MAX_ENTRIES:
                raise ValueError("Outbox entry capacity exceeded; originals are not evicted")
            self._capacity(db, len(capture_raw) + len(declaration_raw) + prepared_budget + ACK_RESERVE_BYTES)
            delivery_id = "delivery-" + uuid.uuid4().hex
            db.execute("INSERT INTO entries VALUES (?,?,?,?,?,?)",
                       (delivery_id, idempotency_key, enqueued_at, capture_raw, declaration_raw, prepared_budget))
            return self._summary(db, delivery_id)

    @staticmethod
    def _checked_prepared(raw, delivery):
        try:
            from ciw.data_sources import descriptor, native_record
            from ciw.control_contracts import validate_artifact
        except ImportError as exc:
            raise ValueError("Compatible NET is required to validate prepared delivery bytes") from exc
        retained = parse_json(raw)
        native = native_record(retained)
        metadata = native.get("metadata", {})
        if json_bytes(metadata.get("link_delivery")) != json_bytes(delivery):
            raise ValueError("Prepared NET artifact differs from immutable queued evidence")
        validate_artifact(native, json_bytes(delivery))
        info = descriptor(retained)
        if info["data_family"] != "artifact":
            raise ValueError("Require NET artifact retention")
        return info

    def prepare(self, delivery_id, *, dataset_id, recorded_at):
        """Freeze one NET-owned artifact before any attempt to deliver it."""
        text(dataset_id)
        timestamp(recorded_at)
        with self._transaction() as db:
            delivery = self._entry(db, delivery_id)
            existing = db.execute("SELECT * FROM prepared WHERE delivery_id=?", (delivery_id,)).fetchone()
            if existing:
                if existing["dataset_id"] != dataset_id or existing["recorded_at"] != recorded_at:
                    raise ValueError("Prepared dataset identity and retention time are immutable")
                self._checked_prepared(existing["source_bytes"], delivery)
                return self._summary(db, delivery_id)
            from .net import retain_delivery
            retained = retain_delivery(delivery, dataset_id=dataset_id, recorded_at=recorded_at)
            raw = json_bytes(retained)
            self._checked_prepared(raw, delivery)
            budget = db.execute("SELECT prepared_budget_bytes FROM entries WHERE delivery_id=?", (delivery_id,)).fetchone()[0]
            if len(raw) > budget:
                raise ValueError("Prepared NET envelope exceeds this entry's reserved byte budget; original evidence is retained")
            self._capacity(db, len(raw), release_preparation=budget)
            db.execute("INSERT INTO prepared VALUES (?,?,?,?)", (delivery_id, dataset_id, recorded_at, raw))
            return self._summary(db, delivery_id)

    def prepared_bytes(self, delivery_id):
        with self._connection() as db:
            delivery = self._entry(db, delivery_id)
            prepared = db.execute("SELECT source_bytes FROM prepared WHERE delivery_id=?", (delivery_id,)).fetchone()
            if prepared is None:
                raise ValueError("Delivery must be prepared by NET before synchronization")
            self._checked_prepared(prepared[0], delivery)
            return prepared[0]

    def synchronize(self, delivery_id, *, workspace_path, received_at):
        """Deliver through the bundled gateway; commit ACK only after its readback.

        A crash after workspace persistence but before ACK storage is recovered by
        delivering the same immutable prepared bytes. NET performs deduplication.
        """
        timestamp(received_at)
        from .gateway import NetWorkspaceGateway
        gateway = NetWorkspaceGateway(workspace_path)
        target = str(gateway.workspace_path)
        raw = self.prepared_bytes(delivery_id)
        with self._transaction() as db:
            prior = db.execute("SELECT workspace_path FROM targets WHERE delivery_id=?", (delivery_id,)).fetchone()
            if prior is not None and prior[0] != target:
                raise ValueError("Delivery is already bound to a different NET workspace")
            if prior is None:
                db.execute("INSERT INTO targets VALUES (?,?)", (delivery_id, target))
            existing = db.execute("SELECT receipt_json FROM acknowledgements WHERE delivery_id=?", (delivery_id,)).fetchone()
            if existing is not None:
                return parse_json(existing[0])  # Historical durable ACK; not a current availability probe.
        receipt = gateway.deliver(raw, delivery_id=delivery_id, received_at=received_at)
        self._validate_ack(receipt, delivery_id, target, parse_json(raw)["source_id"])
        receipt_raw = json_bytes(receipt)
        if len(receipt_raw) > ACK_RESERVE_BYTES:
            raise ValueError("Gateway acknowledgement exceeds reserved capacity")
        with self._transaction() as db:
            existing = db.execute("SELECT receipt_json FROM acknowledgements WHERE delivery_id=?", (delivery_id,)).fetchone()
            if existing is None:
                self._capacity(db, len(receipt_raw), release_ack_reserve=True)
                db.execute("INSERT INTO acknowledgements VALUES (?,?)", (delivery_id, receipt_raw))
                return receipt
            first = parse_json(existing[0])
            self._validate_ack(first, delivery_id, target, receipt["data_source_id"])
            return first

    @staticmethod
    def _validate_ack(receipt, delivery_id, target, source_id):
        exact_keys(receipt, {"schema", "delivery_id", "received_at", "status", "workspace_path", "workbench_source_id",
                            "data_source_id", "physical_validation", "state_admission", "hardware_actuation"})
        if receipt["schema"] != "notation.link.ack.v1" or receipt["status"] != "acknowledged":
            raise ValueError("Gateway did not provide a durable acknowledgement")
        if receipt["delivery_id"] != delivery_id or receipt["workspace_path"] != target or receipt["data_source_id"] != source_id:
            raise ValueError("Acknowledgement does not match the prepared delivery and target")
        timestamp(receipt["received_at"])
        text(receipt["workbench_source_id"])
        if any(receipt[key] != "not_performed" for key in {"physical_validation", "state_admission", "hardware_actuation"}):
            raise ValueError("Acknowledgement cannot grant qualification or actuation authority")

    def _summary(self, db, delivery_id):
        delivery = self._entry(db, delivery_id)
        prepared = db.execute("SELECT dataset_id, recorded_at FROM prepared WHERE delivery_id=?", (delivery_id,)).fetchone()
        ack = db.execute("SELECT receipt_json FROM acknowledgements WHERE delivery_id=?", (delivery_id,)).fetchone()
        target = db.execute("SELECT workspace_path FROM targets WHERE delivery_id=?", (delivery_id,)).fetchone()
        return {"delivery_id": delivery_id, "capture_id": delivery["capture"]["capture_id"],
                "product": delivery["capture"]["product"], "enqueued_at": delivery["enqueued_at"],
                "state": "acknowledged" if ack else "prepared" if prepared else "queued",
                "workspace_path": target[0] if target else None,
                "dataset_id": prepared[0] if prepared else None,
                "net_retained_at": prepared[1] if prepared else None,
                "acknowledgement": parse_json(ack[0]) if ack else None}

    def status(self, delivery_id=None):
        with self._connection() as db:
            if delivery_id is not None:
                return self._summary(db, delivery_id)
            ids = [row[0] for row in db.execute("SELECT delivery_id FROM entries ORDER BY rowid")]
            return [self._summary(db, identity) for identity in ids]

    def delivery(self, delivery_id):
        """Return a detached copy of the retained acquisition/runtime envelope."""
        with self._connection() as db:
            return self._entry(db, delivery_id)
