"""Rank Conda releases and reconcile exact project locks without fetching any archives."""

import re
from collections import Counter, defaultdict

from rattler import Version
from rattler.exceptions import InvalidVersionError

from .project_locks import locked_build
from .repodata import identity

_BASE = "https://conda.anaconda.org/conda-forge/linux-64/"
_UNAVAILABLE = ("removed", "revoked", "absent")


def recent(releases):
    """Keep every spelling tied for the greatest Conda version, including prereleases."""
    selected, unranked = set(), []
    for name, versions in releases.items():
        ranked = {}
        for spelling in versions:
            try:
                ranked[spelling] = Version(spelling)
            except InvalidVersionError:
                unranked.append((name, spelling))
        latest = max(ranked.values(), default=None)
        selected.update((name, v) for v, rank in ranked.items() if rank == latest)
    return selected, sorted(unranked)


def candidate(filename, record):
    """Return a transport-ready identity or None for valid, unusable evidence."""
    identity(filename)
    if record in _UNAVAILABLE:
        return None
    if not isinstance(record, list) or len(record) != 3:
        raise ValueError(f"Invalid archive record: {filename}")
    digest, size, timestamp = record
    if ((digest is not None and (not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest)))
            or (size is not None and (type(size) is not int or size <= 0))
            or (timestamp is not None and (type(timestamp) is not int or timestamp < 0))):
        raise ValueError(f"Invalid archive metadata: {filename}")
    if digest is None or size is None:
        return None
    try:
        build = locked_build(_BASE + filename, {"sha256": digest, "size": size})
    except ValueError:
        return None
    return {**build, "timestamp": timestamp}


def _lock_status(lock, record):
    if lock["channel"] != "conda-forge":
        return "other_channel"
    if lock["subdir"] != "linux-64":
        return "noarch"
    if record is None:
        raise ValueError(f"Missing lock evidence: {lock['url']}")
    if record in _UNAVAILABLE:
        return record
    if None in record[:2]:
        return "incomplete"
    if record[0] != lock["sha256"]:
        return "changed_sha256"
    if record[1] != lock["size"]:
        return "changed_size"
    return "exact"


def _reconcile(releases, grouped, latest):
    """Reconcile every recent release. Older releases include only the requested locks."""
    for name, version in latest | grouped.keys():
        counts = releases.get(name, {}).get(version)
        observed = [0, 0, 0]
        for formats in grouped[name, version].values():
            if len(formats) == 2:
                observed[2] += 1
            elif "conda" in formats:
                observed[0] += 1
            else:
                observed[1] += 1
        if not counts or ((name, version) in latest and counts != observed):
            raise ValueError(f"Archive counts disagree with census: {name} {version}")
        modern, legacy, dual = observed
        modern_only, legacy_only, both = counts
        required_dual = dual + max(0, modern - modern_only) + max(0, legacy - legacy_only)
        if required_dual > both:
            raise ValueError(f"Locked variants exceed census: {name} {version}")


def select(releases, records, locks):
    """Choose one preferred encoding per recent variant plus all exact locked archives."""
    if not isinstance(records, dict):
        raise ValueError("Expected archive records by filename")
    latest, unranked = recent(releases)
    requested = set()
    for digest, lock in locks.items():
        checked = locked_build(lock["url"], lock)
        if checked["sha256"] != digest or any(lock[k] != v for k, v in checked.items()):
            raise ValueError(f"Invalid project lock: {digest}")
        if lock["url"].startswith(_BASE):
            requested.add(lock["url"].split("/")[-1])

    grouped = defaultdict(lambda: defaultdict(dict))
    candidates, digests = {}, {}
    for filename, record in records.items():
        name, version, build, fmt = identity(filename)
        if filename not in requested and ((name, version) not in latest or record in _UNAVAILABLE):
            raise ValueError(f"Unexpected archive evidence: {filename}")
        candidates[filename] = candidate(filename, record)
        if record in _UNAVAILABLE:
            continue
        digest = record[0]
        if digest and digests.setdefault(digest, filename) != filename:
            raise ValueError(f"Conflicting archive digest: {digest}")
        grouped[name, version][build][fmt] = filename
    _reconcile(releases, grouped, latest)

    statuses, exact = {}, set()
    for digest, lock in sorted(locks.items()):
        filename = lock["url"].split("/")[-1]
        status = _lock_status(lock, records.get(filename))
        statuses[digest] = {"filename": filename, "status": status}
        if status == "exact":
            exact.add(filename)
    preferred = {formats.get("conda") or formats["tar.bz2"]
                 for release in latest for formats in grouped[release].values()}
    selected = preferred | exact
    skipped, builds = {}, {}
    for filename in sorted(selected):
        ready = candidates[filename]
        if ready is None:
            skipped[filename] = "incomplete" if None in records[filename][:2] else "unsupported_transport"
        else:
            ready.update(locked=filename in exact, recent=filename in preferred)
            builds[ready["sha256"]] = ready
    locked_variants = {identity(f)[:3] for f in exact}
    older = sum(variant[:2] not in latest for variant in locked_variants)
    counts = {
        "recent_releases": len(latest), "recent_variants": len(preferred),
        "selected_variants": len(preferred) + older,
        "selected_archives": len(selected), "ready_archives": len(builds),
        "ready_bytes": sum(row["size"] for row in builds.values()),
        "locks": dict(Counter(row["status"] for row in statuses.values())),
        "skipped": dict(Counter(skipped.values())),
    }
    return {"counts": counts, "unranked": [list(r) for r in unranked],
            "locks": statuses, "skipped": skipped}, builds
