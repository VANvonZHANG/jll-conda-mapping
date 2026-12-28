"""Cache signed review inventories and enforce the newest known revocations."""

import fcntl
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import UTC
from pathlib import Path

from .evidence import digest
from .publish import encode
from .review import verify_bundle


@contextmanager
def _locked(directory, mode):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, mode)
        yield fd
    finally:
        os.close(fd)


def _replace(path, value, directory_fd):
    with tempfile.TemporaryDirectory(dir=path.parent) as scratch:
        temporary = Path(scratch) / path.name
        with temporary.open("wb") as stream:
            stream.write(encode(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        os.fsync(directory_fd)


def _read(path):
    if path.is_symlink():
        raise ValueError("Unexpected cache link")
    raw = path.read_bytes()
    result = json.loads(raw)
    if encode(result) != raw:
        raise ValueError("Invalid cache encoding")
    return result


def _checkpoint(directory):
    path = directory / "checkpoint.json"
    try:
        saved = _read(path)
    except FileNotFoundError:
        if any(directory.glob("*.json")):
            raise ValueError("Missing review checkpoint") from None
        return None
    state = saved.get("state") if isinstance(saved, dict) else None
    if (not isinstance(state, dict) or state.keys() != {"payload", "last_sync", "failures"}
            or digest(state) != saved.get("digest")
            or digest(state["payload"]["origin"]) != directory.name):
        raise ValueError("Damaged review checkpoint")
    return state


def _check_update(previous, incoming):
    if incoming["sequence"] < previous["sequence"]:
        raise ValueError("Review rollback")
    if incoming["sequence"] == previous["sequence"] and digest(incoming) != digest(previous):
        raise ValueError("Conflicting review snapshots")
    for field in ("approvals", "revocations"):
        retained = {digest(item) for item in incoming[field]}
        if any(digest(item) not in retained for item in previous[field]):
            raise ValueError(f"Missing prior {field}")


def _timestamp(now):
    if now.utcoffset() is None:
        raise ValueError("Supply a timezone-aware clock")
    return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sync(root, bundle, policy, now):
    stamp = _timestamp(now)
    payload = verify_bundle(bundle, policy)
    if payload["issued_at"] > stamp:
        raise ValueError("Review issued in the future")
    snapshot_id = digest(payload)
    failures = sorted(digest(f) for f in bundle["evidence"]["findings"] if f["result"] == "fail")
    directory = Path(root) / digest(policy["origin"])
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _locked(directory, fcntl.LOCK_EX) as fd:
        previous = _checkpoint(directory)
        if previous is not None:
            _check_update(previous["payload"], payload)
            if not set(previous["failures"]) <= set(failures):
                raise ValueError("Missing prior counterexamples")
            if previous["last_sync"] > stamp:
                raise ValueError("Clock precedes the previous sync")
        state = {"payload": payload, "last_sync": stamp, "failures": failures}
        _replace(directory / "checkpoint.json", {"state": state, "digest": digest(state)}, fd)
        _replace(directory / f"{snapshot_id}.json", bundle, fd)
    return snapshot_id


def inspect(root, snapshot_id, approval_id, policy, now):
    if not all(re.fullmatch("[a-f0-9]{64}", key) for key in (snapshot_id, approval_id)):
        raise ValueError("Supply full snapshot and approval digests")
    stamp = _timestamp(now)
    directory = Path(root) / digest(policy["origin"])
    result = {"approved": False, "origin": policy["origin"], "last_sync": None, "stale": True}

    def read_snapshot(key):
        payload = verify_bundle(_read(directory / f"{key}.json"), policy)
        if digest(payload) != key:
            raise ValueError("Snapshot identity mismatch")
        return payload

    try:
        with _locked(directory, fcntl.LOCK_SH):
            state = _checkpoint(directory)
            if state is None:
                return {**result, "status": "OfflineMiss"}
            result["last_sync"] = state["last_sync"]
            current_id = digest(state["payload"])
            current = read_snapshot(current_id)
            previous = current if current_id == snapshot_id else read_snapshot(snapshot_id)
            _check_update(previous, current)
    except FileNotFoundError:
        return {**result, "status": "OfflineMiss"}
    except (OSError, ValueError, KeyError, TypeError):
        return {**result, "status": "Corrupt"}

    expires = min(previous["expires_at"], current["expires_at"])
    result["stale"] = not max(state["last_sync"], previous["issued_at"]) <= stamp < expires
    approval = next((a for a in previous["approvals"] if digest(a) == approval_id), None)
    if approval is None:
        return {**result, "status": "Unknown"}
    result.update(approval=approval, reviewer=previous["reviewer"], mapping_commit=previous["mapping_commit"],
                  current_reviewer=current["reviewer"], expires_at=expires)
    for revocation in current["revocations"]:
        if revocation["target"] == approval_id:
            return {**result, "status": "Revoked", "revocation": revocation}
    if result["stale"]:
        return {**result, "status": "Stale"}
    return {**result, "status": "Approved", "approved": True}
