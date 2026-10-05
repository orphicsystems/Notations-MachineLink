"""Bounded file IO and strict JSON, with create-only output publication."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import stat
import tempfile

MAX_RAW_BYTES = 1024 * 1024
MAX_JSON_BYTES = 8 * 1024 * 1024


def json_bytes(value):
    validate_json_tree(value)
    raw = (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError("JSON exceeds the 8 MiB profile")
    return raw


def validate_json_tree(value, depth=0):
    if depth > 24:
        raise ValueError("JSON nesting exceeds profile")
    if value is None or type(value) is bool or type(value) is int:
        return
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("Non-finite number")
        return
    if type(value) is str:
        if len(value) > MAX_JSON_BYTES:
            raise ValueError("String exceeds profile")
        return
    if type(value) is list:
        if len(value) > 10000:
            raise ValueError("List exceeds profile")
        for item in value:
            validate_json_tree(item, depth + 1)
        return
    if type(value) is dict:
        if len(value) > 256 or any(type(k) is not str for k in value):
            raise ValueError("Invalid object keys")
        for item in value.values():
            validate_json_tree(item, depth + 1)
        return
    raise ValueError("Require JSON values")


def _pairs(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate JSON key: " + key)
        value[key] = item
    return value


def parse_json(raw):
    if type(raw) is not bytes or not raw or len(raw) > MAX_JSON_BYTES:
        raise ValueError("JSON must be nonempty and at most 8 MiB")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                           parse_constant=lambda x: (_ for _ in ()).throw(ValueError("Non-finite number")))
        validate_json_tree(value)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("Invalid UTF-8 or overly nested JSON") from exc
    return value


def read_file(path, maximum=MAX_RAW_BYTES):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("Symbolic-link inputs are outside the offline profile")
    # O_NONBLOCK also prevents blocking on a FIFO during a path-race; fstat then refuses it.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Require a regular input file")
        raw = stream.read(maximum + 1)
    if not raw or len(raw) > maximum:
        raise ValueError("Input is empty or exceeds its byte budget")
    return raw


def local_source(root, relative):
    if type(relative) is not str or not relative or "\\" in relative:
        raise ValueError("Require a relative source filename")
    path = Path(relative)
    if path.is_absolute() or any(part in {"..", "."} for part in path.parts):
        raise ValueError("Source path must stay under the manifest directory")
    root = Path(root).resolve()
    target = root / path
    current = root
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Symbolic-link sources are outside the offline profile")
    if not target.resolve().is_relative_to(root):
        raise ValueError("Source path escapes manifest directory")
    return target


def save_new(path, value):
    raw = json_bytes(value)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".link-", dir=path.parent) as directory:
        staged = Path(directory) / "capture.json"
        with staged.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(staged, path)  # Atomic create-only, including when target is a symlink.
