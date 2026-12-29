"""Resume serial manifest reads within one explicit budget per invocation."""

import fcntl
import hashlib
import json
import os
import re
import time
from pathlib import Path

from . import metadata_cache
from .metadata import Listing
from .meter import BudgetStop, Meter
from .observations import reason
from .project_locks import locked_build
from .publish import encode


def _digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def selection_digest(builds):
    pins = {}
    for digest, build in builds.items():
        pin = locked_build(build["url"], build)
        if (pin["channel"] != "conda-forge" or pin["subdir"] != "linux-64"
                or pin["sha256"] != digest or not pin.items() <= build.items()):
            raise ValueError("Invalid selection identity")
        pins[digest] = pin
    return _digest(pins)


def _checkpoint(identity, row):
    evidence = {"paths_sha256": _digest(row["paths"])} if "paths" in row else row
    payload = {**identity, **evidence}
    return encode({**payload, "checksum": _digest(payload)})


def _missing(build):
    raise ValueError("Missing or corrupt checkpoint listing")


def _resume(path, identity, build, cache, meter):
    data = path.read_bytes()
    record = json.loads(data)
    if not isinstance(record, dict):
        raise ValueError("Invalid checkpoint")
    if "reason" in record and isinstance(record["reason"], str):
        row = {"reason": reason(record["reason"])}
    else:
        result, _ = metadata_cache.lookup(build, cache, inspect=_missing, meter=meter)
        row = {"paths": result.paths}
    if data != _checkpoint(identity, row):
        raise ValueError("Checkpoint differs from the selected archive or listing")
    return row


def _save(path, data, meter, fd):
    meter.before_write(len(data))
    scratch = path.parent / ".batch-pending.tmp"
    with scratch.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(scratch, path)
    meter.stored(len(data))
    os.fsync(fd)


def _read(build, cache, meter, sleep, stats, pause_on_throttle):
    for delay in (1, 2, None):
        result, hit = meter.read(build, cache)
        if isinstance(result, Listing):
            stats["hits"] += hit
            return {"paths": result.paths}
        transient = re.fullmatch(r"HTTP (429|5[0-9]{2})", result.reason)
        timeout = "timed out" in result.reason.lower() or result.reason.lower() in {"timeout", "timeouterror"}
        if pause_on_throttle and delay is None and result.reason == "HTTP 429":
            raise BudgetStop("HTTP 429")
        if delay is None or not (transient or timeout):
            return {"reason": reason(result.reason)}
        if meter.cost()["requests"] == meter.limits()["requests"]:
            raise BudgetStop("requests")
        if meter.remaining() <= delay:
            raise BudgetStop("seconds")
        sleep(delay)
        stats["retries"] += 1


def _lock_and_measure(fd, workdir, meter):
    while True:
        meter.remaining()
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            time.sleep(min(0.05, meter.remaining()))
    existing = 0
    for path in workdir.rglob("*"):
        meter.remaining()
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError("Unexpected batch file type")
        if path == workdir / ".batch-pending.tmp":
            path.unlink()
        elif path.is_file():
            existing += path.stat().st_size
    return existing


def run_batch(builds, workdir: Path, limits, *, meter_factory=Meter, sleep=time.sleep, pause_on_throttle=False):
    """Return completed declarations and costs. Missing digests remain queued."""
    selection = selection_digest(builds)
    version = metadata_cache.READER_VERSION
    key = {"reader_version": version, "selection_sha256": selection}
    stats = {**key, "stopped": None, "resumed": 0, "hits": 0, "retries": 0}
    declarations = {}
    existing = 0

    def reserve(projected):
        if existing + projected["storage_bytes"] > limits["storage_bytes"]:
            raise BudgetStop("storage_bytes")

    meter = meter_factory(**limits, reserve=reserve)
    workdir.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(workdir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        existing = _lock_and_measure(fd, workdir, meter)
        for digest, build in sorted(builds.items()):
            meter.remaining()
            identity = {**key, "sha256": digest}
            checkpoint = workdir / f"v{version}-{selection}-{digest}.json"
            cache = workdir / _digest(locked_build(build["url"], build))
            if checkpoint.exists():
                row = _resume(checkpoint, identity, build, cache, meter)
                stats["resumed"] += 1
            else:
                row = _read(build, cache, meter, sleep, stats, pause_on_throttle)
                _save(checkpoint, _checkpoint(identity, row), meter, fd)
            declarations[digest] = row
    except BudgetStop as stop:
        stats["stopped"] = str(stop)
    finally:
        os.close(fd)
    return declarations, {**stats, "cost": meter.cost(), "queued": len(builds) - len(declarations)}
