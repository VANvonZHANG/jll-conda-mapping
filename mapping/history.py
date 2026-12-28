"""Choose bounded historical batches from the same census as the current builds."""

import hashlib
import re
from collections import Counter, defaultdict, deque

from .publish import encode
from .repodata import identity
from .selection import candidate, recent

MODERN, LEGACY = "conda", "tar.bz2"


def _draw(available, requested, providers, limit):
    groups = defaultdict(list)
    for (name, version, fmt), count in available.items():
        if count < 0:
            raise ValueError("Historical exclusions exceed release counts")
        if count:
            tier = "requested" if (name, version) in requested else "uncovered" if name in providers else "other"
            groups[tier, fmt].append((name, version, fmt))

    def rank(slot):
        return hashlib.sha256(f"{slot[0]}/{slot[1]}".encode()).digest()

    slots = []
    for tier in ("requested", "uncovered", "other"):
        queues = [deque(sorted(groups[tier, fmt], key=rank)) for fmt in (MODERN, LEGACY)]
        while any(queues):
            for queue in queues:
                if len(slots) == limit:
                    return slots
                if queue:
                    slot = queue.popleft()
                    slots.append((slot, tier))
                    available[slot] -= 1
                    if available[slot]:
                        queue.append(slot)
    return slots


def _inventory(releases, archives, current):
    latest, unranked = recent(releases)
    available = {}
    for name, versions in releases.items():
        for version, (modern, legacy, dual) in versions.items():
            available[name, version, MODERN] = modern + dual
            available[name, version, LEGACY] = legacy
    total = sum(available.values())
    occupied = set()
    dual_locks = {}
    dual_counts = Counter()
    for filename in sorted(current):
        name, version, build, fmt = identity(filename)
        variant = name, version, build
        if variant in occupied:
            continue
        occupied.add(variant)
        if fmt == LEGACY:
            sibling = filename.removesuffix(".tar.bz2") + ".conda"
            if isinstance(archives.get(sibling), list):
                dual_counts[name, version] += 1
                if dual_counts[name, version] > releases[name][version][2]:
                    raise ValueError("Unexpected dual lock")
                candidate(sibling, archives[sibling])
                dual_locks[sibling] = archives[sibling]
                fmt = MODERN
        if not available.get((name, version, fmt)):
            raise ValueError("Current selection exceeds census counts")
        available[name, version, fmt] -= 1
    historical = total - len(occupied)
    if any(available[n, v, f] for n, v in latest for f in (MODERN, LEGACY)):
        raise ValueError("Recent selection does not match the census")
    for name, version in unranked:
        for fmt in (MODERN, LEGACY):
            available[name, version, fmt] = 0
    return available, occupied, dual_locks, historical, set(unranked)


def _select(releases, archives, builds, skipped, requested, providers, limit, *, complete):
    if type(limit) is not int or not 1 <= limit <= 8:
        raise ValueError("Expected a historical batch size between one and eight")
    requested = {(name, version) for name, version in requested}
    providers = set(providers)
    for name, version in requested:
        if identity(f"{name}-{version}-0.conda")[:2] != (name, version):
            raise ValueError("Invalid release")
    if any(not re.fullmatch("[a-z0-9_.-]+", name) for name in providers):
        raise ValueError("Invalid provider name")

    current = set(skipped) | {b["url"].split("/")[-1] for b in builds.values()}
    available, occupied, dual_locks, historical, unranked = _inventory(releases, archives, current)
    withdrawn, examples, blocked = {}, {}, {}
    choices = defaultdict(list)
    for filename, row in archives.items():
        name, version, build, fmt = identity(filename)
        if row in ("removed", "revoked"):
            if filename in current:
                raise ValueError("Current selection contains a withdrawal")
            if (name, version) in requested:
                withdrawn[filename] = row
            else:
                examples[row] = min(filename, examples.get(row, filename))
            continue
        if (name, version, build) in occupied:
            continue
        if fmt == LEGACY and isinstance(archives.get(filename.removesuffix(".tar.bz2") + ".conda"), list):
            continue
        slot = name, version, fmt
        if slot not in available:
            raise ValueError("Unknown historical release")
        if (name, version) in unranked:
            continue
        if candidate(filename, row) is None:
            blocked[filename] = row
            available[slot] -= 1
        else:
            choices[slot].append(filename)
    withdrawn.update({filename: status for status, filename in examples.items()})
    if complete and any(len(choices.get(slot, ())) != count for slot, count in available.items()):
        raise ValueError("Historical archive counts disagree with census")
    eligible = sum(available.values())
    slots = _draw(available, requested, providers, limit)
    records, reasons, selected = {}, {}, {}
    used = Counter()
    for slot, tier in slots:
        if used[slot] >= len(choices[slot]):
            raise ValueError("Historical batch lacks the required release or format")
        filename = sorted(choices[slot])[used[slot]]
        used[slot] += 1
        pin = candidate(filename, archives[filename])
        digest = pin["sha256"]
        if digest in selected or digest in builds:
            raise ValueError("Conflicting historical digest")
        selected[digest] = pin
        records[filename] = archives[filename]
        reasons[filename] = tier
    counts = {
        "historical": historical, "excluded": historical - eligible, "eligible": eligible,
        "selected": len(selected), "remaining": historical - len(selected),
    }
    return {
        "requested": [list(r) for r in sorted(requested)], "providers": sorted(providers), "limit": limit,
        "counts": counts, "records": records, "withdrawn": withdrawn, "reasons": reasons,
        "blocked": blocked, "dual_locks": dual_locks,
    }, selected


def select(releases, archives, builds, skipped, *, requested=(), providers=(), limit=8):
    """Exclude current and previously completed builds before drawing a new batch."""
    for digest, build in builds.items():
        row = archives.get(build["url"].split("/")[-1])
        if not isinstance(row, list) or row[:2] != [digest, build["size"]]:
            raise ValueError("Current pin differs from historical source")
    return _select(releases, archives, builds, skipped, requested, providers, limit, complete=True)


def replay(releases, builds, skipped, evidence):
    """Check the recorded draw against aggregate counts without requesting an index."""
    archives = {**evidence["records"], **evidence["withdrawn"], **evidence["blocked"], **evidence["dual_locks"]}
    expected, selected = _select(releases, archives, builds, skipped, evidence["requested"],
                                 evidence["providers"], evidence["limit"], complete=False)
    if encode(expected) != encode(evidence):
        raise ValueError("Historical selection differs from replay")
    return selected
