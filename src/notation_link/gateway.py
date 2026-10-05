"""Local, offline NET ingress with durable, replay-safe acknowledgements.

This adapter uses installed NET APIs. It owns neither evidence identities nor
scientific admission. A workspace must be dedicated to offline gateway use:
NET's interactive Session writer does not participate in the advisory lock.
All gateway writers must use this adapter and leave its sibling lock file in
place. Snapshot checks detect observed outside changes, but cannot make an
uncooperative concurrent writer safe. POSIX local filesystems with working
flock, atomic rename and fsync are required; network filesystems are unsupported.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
import os
from pathlib import Path
import stat
import tempfile
import threading
from weakref import WeakValueDictionary

from .capture import text, timestamp
from .io import MAX_JSON_BYTES, json_bytes, parse_json
from .net import validate_delivery

MAX_WORKSPACE_BYTES = 128 * 1024 * 1024
ACK_SCHEMA = "notation.link.ack.v1"
_LOCKS: WeakValueDictionary = WeakValueDictionary()
_LOCKS_GUARD = threading.Lock()


class GatewayError(ValueError):
    """Delivery was not acknowledged; the caller must retain its prepared bytes."""


class WorkspaceBusyError(GatewayError):
    """Another local writer owns the workspace; retry the same prepared bytes."""


def _net_api():
    try:
        from ciw.session import Session, loads_json
        from ciw.data_sources import native_record
        from ciw.control_contracts import validate_artifact
    except ImportError as exc:
        raise GatewayError("NET workspace ingress is unavailable; install a compatible NET build") from exc
    return Session, loads_json, native_record, validate_artifact


def _posix():
    try:
        import fcntl
    except ImportError as exc:
        raise GatewayError("The local NET gateway requires POSIX advisory file locking") from exc
    if not all(hasattr(os, name) for name in ("O_NOFOLLOW", "O_DIRECTORY")):
        raise GatewayError("The local NET gateway requires no-follow file and directory opens")
    return fcntl


def _path(path):
    # Do not resolve away symlinks before checking them, including parent dirs.
    if ".." in Path(path).parts:
        raise GatewayError("Workspace paths must not contain parent traversal")
    path = Path(os.path.abspath(os.fspath(path)))
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        if stat.S_ISLNK(current.lstat().st_mode):
            raise GatewayError("Symbolic-link workspace paths are not supported")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise GatewayError("Workspace must be an existing regular file with one hard link")
    if info.st_uid != os.geteuid():
        raise GatewayError("Workspace must be owned by the gateway user")
    if hasattr(os, "listxattr") and os.listxattr(path, follow_symlinks=False):
        raise GatewayError("Workspace extended attributes require an unsupported preservation policy")
    return path


def _open_regular(path, *, write=False, create=False):
    flags = (os.O_RDWR if write else os.O_RDONLY) | os.O_NOFOLLOW | os.O_NONBLOCK
    if create:
        flags |= os.O_CREAT
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise GatewayError("Workspace and lock must be regular single-link files")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _read_fd(fd):
    before = os.fstat(fd)
    if not 0 < before.st_size <= MAX_WORKSPACE_BYTES:
        raise GatewayError("NET workspace must be nonempty and at most 128 MiB")
    os.lseek(fd, 0, os.SEEK_SET)
    chunks, size = [], 0
    while True:
        chunk = os.read(fd, min(1024 * 1024, MAX_WORKSPACE_BYTES + 1 - size))
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
        if size > MAX_WORKSPACE_BYTES:
            raise GatewayError("NET workspace exceeds its byte budget")
    after = os.fstat(fd)
    if _fingerprint(before) != _fingerprint(after) or size != after.st_size:
        raise GatewayError("Workspace changed while being read")
    return b"".join(chunks), _fingerprint(after)


def _read_workspace(path):
    fd = _open_regular(path)
    try:
        return _read_fd(fd)
    finally:
        os.close(fd)


def _fsync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _durable(path):
    fd = _open_regular(path)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    _fsync_directory(path.parent)


@contextmanager
def _locked(path):
    fcntl = _posix()
    with _LOCKS_GUARD:
        local_lock = _LOCKS.setdefault(str(path), threading.Lock())
    if not local_lock.acquire(blocking=False):
        raise WorkspaceBusyError("Another gateway delivery owns this workspace")
    lock_fd = workspace_fd = None
    try:
        _path(path)
        lock_path = path.with_name(path.name + ".link-gateway.lock")
        lock_fd = _open_regular(lock_path, write=True, create=True)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            workspace_fd = _open_regular(path)
            fcntl.flock(workspace_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise WorkspaceBusyError("Another process owns the NET workspace lock") from exc
        # The lock file is permanent. Unlinking it would create split locks.
        yield workspace_fd, lock_fd, lock_path
    finally:
        for fd in (workspace_fd, lock_fd):
            if fd is not None:
                os.close(fd)
        local_lock.release()


def _delivery(native):
    metadata = native.get("metadata", {})
    return metadata.get("link_delivery") if type(metadata) is dict else None


def _accepted(session, delivery_id, source_bytes, data_source_id, native_record):
    matched = []
    for descriptor in session.workbench.list_sources():
        if descriptor["kind"] != "data-record":
            continue
        source = session.workbench.get_source(descriptor["source_id"])
        native = native_record(source)  # NET validates retained bytes and both identities.
        delivery = _delivery(native)
        if type(delivery) is dict and delivery.get("delivery_id") == delivery_id:
            if (base64.b64decode(source["bytes_b64"], validate=True) != source_bytes
                    or source["data"]["source_id"] != data_source_id):
                raise GatewayError("Delivery ID is already retained with different prepared bytes")
            matched.append(source)
    if len(matched) > 1:
        raise GatewayError("Workspace contains duplicate claims for this delivery ID")
    return matched[0] if matched else None


def _preserves_workspace(before, after, accepted):
    mutable = {"saved_at", "workspace_version", "workbench"}
    if ({k: v for k, v in before.items() if k not in mutable}
            != {k: v for k, v in after.items() if k not in mutable}):
        raise GatewayError("NET save would change unrelated workspace fields; delivery refused")
    expected_version = max(before["workspace_version"], 3)
    if after.get("workspace_version") != expected_version:
        raise GatewayError("NET save would change the workspace version unexpectedly")
    old = before.get("workbench", {"schema": "ciw.retained-workbench.v1", "revision": 0,
                                   "sources": [], "bundles": []})
    new = after.get("workbench", {})
    if ({k: v for k, v in old.items() if k not in {"revision", "sources"}}
            != {k: v for k, v in new.items() if k not in {"revision", "sources"}}
            or new.get("revision") != old["revision"] + 1
            or new.get("sources") != old["sources"] + [accepted]):
        raise GatewayError("NET save would alter existing workbench evidence; delivery refused")


class NetWorkspaceGateway:
    """Deliver immutable prepared NET data-source bytes to one offline workspace.

    Receipt IDs come from NET. A returned ACK proves only that these exact bytes
    were retained and reopened locally, not authentication or physical validity.
    Errors after replacement are intentionally unacknowledged: replaying the
    same prepared bytes completes durability checks without another source.
    """

    def __init__(self, workspace_path):
        _posix()
        self.workspace_path = _path(workspace_path)

    def deliver(self, source_bytes, *, delivery_id, received_at):
        text(delivery_id, "delivery_id")
        timestamp(received_at)
        if type(source_bytes) is not bytes or not 0 < len(source_bytes) <= MAX_JSON_BYTES:
            raise GatewayError("Prepared NET source must be immutable bytes of at most 8 MiB")
        Session, loads_json, native_record, validate_artifact = _net_api()
        prepared = parse_json(source_bytes)
        native = native_record(prepared)
        delivery = _delivery(native)
        if (prepared.get("data_family") != "artifact" or type(delivery) is not dict
                or delivery.get("schema") != "notation.link.delivery.v1"
                or delivery.get("delivery_id") != delivery_id):
            raise GatewayError("Prepared NET artifact must bind this Link delivery ID")
        validate_delivery(delivery)
        validate_artifact(native, json_bytes(delivery))
        data_source_id = prepared["source_id"]
        path = self.workspace_path
        with _locked(path) as (workspace_fd, lock_fd, lock_path):
            original_bytes, original_stamp = _read_fd(workspace_fd)
            original = loads_json(original_bytes.decode("utf-8"))
            # NET reopen emits recording/result files: isolate those derived
            # copies, so no original capture or unrelated output is overwritten.
            with tempfile.TemporaryDirectory(prefix=".link-gateway-", dir=path.parent) as directory:
                temporary = Path(directory)
                snapshot = temporary / "original.json"
                snapshot.write_bytes(original_bytes)
                session = Session.from_workspace(snapshot, output_dir=temporary / "reopened")
                accepted = _accepted(session, delivery_id, source_bytes, data_source_id, native_record)
                if accepted is None:
                    descriptor = session.workbench.add_source({
                        "kind": "data-record", "label": "Link delivery",
                        "bytes_b64": base64.b64encode(source_bytes).decode("ascii"),
                    })
                    accepted = _accepted(session, delivery_id, source_bytes, data_source_id, native_record)
                    if accepted is None or accepted["source_id"] != descriptor["source_id"]:
                        raise GatewayError("NET did not accept the exact prepared source")
                    staged = temporary / "workspace.json"
                    session.save_workspace(staged)
                    staged_bytes, _ = _read_workspace(staged)
                    _preserves_workspace(original, loads_json(staged_bytes.decode("utf-8")), accepted)
                    checked = Session.from_workspace(staged, output_dir=temporary / "checked")
                    if _accepted(checked, delivery_id, source_bytes, data_source_id, native_record) != accepted:
                        raise GatewayError("Staged NET workspace failed retained-source validation")
                    _durable(staged)
                    _path(path)
                    if _read_workspace(path) != (original_bytes, original_stamp):
                        raise GatewayError("Workspace changed during delivery; refusing to overwrite it")
                    current_lock = lock_path.lstat()
                    held_lock = os.fstat(lock_fd)
                    if (current_lock.st_dev, current_lock.st_ino) != (held_lock.st_dev, held_lock.st_ino):
                        raise GatewayError("Workspace lock changed during delivery")
                    # NET saved a complete sibling file. Keep the prior file's
                    # ordinary access mode rather than widening its permissions.
                    original_info, staged_info = os.fstat(workspace_fd), staged.stat()
                    if (original_info.st_uid, original_info.st_gid) != (staged_info.st_uid, staged_info.st_gid):
                        raise GatewayError("Atomic replacement cannot preserve workspace ownership")
                    os.chmod(staged, stat.S_IMODE(original_info.st_mode))
                    os.replace(staged, path)
                # Covers both new commits and retries after commit-before-ACK.
                _durable(path)
                committed_bytes, _ = _read_workspace(path)
                reopened = Session.from_workspace(path, output_dir=temporary / "committed")
                final = _accepted(reopened, delivery_id, source_bytes, data_source_id, native_record)
                if final != accepted or _read_workspace(path)[0] != committed_bytes:
                    raise GatewayError("Committed NET workspace failed retained-source validation")
                return {
                    "schema": ACK_SCHEMA, "delivery_id": delivery_id, "received_at": received_at,
                    "workspace_path": str(path), "workbench_source_id": final["source_id"],
                    "data_source_id": final["data"]["source_id"], "status": "acknowledged",
                    "physical_validation": "not_performed", "state_admission": "not_performed",
                    "hardware_actuation": "not_performed",
                }
