"""Reuse declared Conda paths without promoting them to verified file evidence."""

import fcntl
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

from .metadata import Listing, Unchecked, inspect_build, valid_declaration
from .project_locks import locked_build

READER_VERSION = 1


class Reading(NamedTuple):
    result: Listing | Unchecked
    hit: bool


def _record(identity, paths):
    if not isinstance(paths, dict) or not all(valid_declaration(p, k) for p, k in paths.items()):
        raise ValueError("Invalid cached path declarations")
    payload = {"reader_version": READER_VERSION, "expected_build": identity, "paths": paths}
    content = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    payload["record_sha256"] = hashlib.sha256(content).hexdigest()
    return json.dumps(payload, sort_keys=True, ensure_ascii=False).encode() + b"\n"


def _read(path, identity):
    if path.is_symlink() or not path.is_file():
        return None
    try:
        data = path.read_bytes()
        paths = json.loads(data)["paths"]
        if data == _record(identity, paths):
            return Listing(paths, 0, 0)
    except (ValueError, TypeError, KeyError, RecursionError):
        return None


def lookup(build, cache: Path | None, *, inspect=inspect_build, meter=None) -> Reading:
    if cache is None or not build["url"].endswith(".conda"):
        return Reading(inspect(build), False)

    identity = locked_build(build["url"], build)
    directory = cache / f"conda-v{READER_VERSION}" / identity["sha256"]
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = directory / "listing.json"
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if meter is None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        else:
            while True:
                meter.remaining()
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    time.sleep(min(0.05, meter.remaining()))
        prior = _read(target, identity)
        if prior is not None:
            return Reading(prior, True)
        result = inspect(build)
        if isinstance(result, Listing):
            data = _record(identity, result.paths)
            if meter:
                meter.before_write(len(data))
            with tempfile.TemporaryDirectory(dir=directory) as scratch:
                temporary = Path(scratch) / target.name
                with temporary.open("wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, target)
                if meter:
                    meter.stored(len(data))
                os.fsync(fd)
        return Reading(result, False)
    finally:
        os.close(fd)
