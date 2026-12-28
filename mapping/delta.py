"""Refresh selected manifest shards and retire stale declarations."""

import json
from collections import defaultdict

from .batches import selection_digest
from .manifest_batch import counts
from .metadata_cache import READER_VERSION
from .project_locks import locked_build
from .publish import encode
from .select_builds import compact, digest
from .selection import candidate


def _names(builds):
    names = {pin["url"].rsplit("/", 1)[1]: sha for sha, pin in builds.items()}
    if len(names) != len(builds):
        raise ValueError("Conflicting pins for one archive URL")
    return names


def _snapshot(builds, declarations, version):
    selection = selection_digest(builds)
    totals = counts(builds, declarations)
    if type(version) is not int or version < 1:
        raise ValueError("Invalid manifest revision")
    groups = defaultdict(dict)
    for sha, build in builds.items():
        groups[sha[0]][sha] = {"pin": locked_build(build["url"], build), "listing": declarations.get(sha)}
    files = {f"shards/{key}.json": compact(rows) for key, rows in groups.items()}
    index = {"format": 1, "reader_version": version, "selection_sha256": selection, "counts": totals,
             "shards": {name: digest(data) for name, data in files.items()}}
    return {"index.json": encode(index), **files}


def load(files):
    builds, declarations = {}, {}
    try:
        index = json.loads(files["index.json"])
        for name, checksum in index["shards"].items():
            if digest(files[name]) != checksum:
                raise ValueError("Manifest shard checksum mismatch")
            for sha, row in json.loads(files[name]).items():
                builds[sha] = row["pin"]
                if row["listing"] is not None:
                    declarations[sha] = row["listing"]
        version = index["reader_version"]
        if _snapshot(builds, declarations, version) != files:
            raise ValueError("Manifest files differ from canonical replay")
        _names(builds)
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        raise ValueError("Missing or malformed manifest shard") from error
    return version, builds, declarations


def replay(files, *, reader_version=READER_VERSION):
    version, builds, declarations = load(files)
    if version != reader_version:
        raise ValueError("Manifest reader version changed")
    return builds, declarations


def refresh(builds, declarations, *, previous=None, retired=None, reader_version=READER_VERSION):
    """Reuse only matching successes. Absence from a selection alone proves no withdrawal."""
    old_version, old, evidence = load(previous) if previous is not None else (reader_version, {}, {})
    changed = old_version != reader_version
    current, prior = _names(builds), _names(old)
    statuses = {}
    merged = declarations.copy()
    for name, sha in current.items():
        pin = locked_build(builds[sha]["url"], builds[sha])
        if retired and name in retired:
            record = candidate(name, retired[name])
            if record is None or not pin.items() <= record.items():
                raise ValueError("Selected archive conflicts with current index evidence")
        if name not in prior:
            statuses[name] = "added"
        elif old[prior[name]] != pin:
            statuses[name] = "replaced"
        else:
            statuses[name] = "unchanged"
            if changed or "paths" not in evidence.get(sha, {}):
                continue
            if "paths" in merged.get(sha, {}) and merged[sha] != evidence[sha]:
                raise ValueError("Contradictory declarations for an immutable archive")
            merged.setdefault(sha, evidence[sha])

    for name in prior.keys() - current.keys():
        record = (retired or {}).get(name, "unselected")
        if record in ("removed", "revoked", "absent", "unselected"):
            statuses[name] = record
        else:
            candidate(name, record)
            previous_pin = old[prior[name]]
            if None in record[:2]:
                statuses[name] = "incomplete"
            else:
                statuses[name] = "unselected" if record[:2] == [prior[name], previous_pin["size"]] else "replaced"

    files = _snapshot(builds, merged, reader_version)
    return files, {"reader_changed": changed, "reused": len(merged) - len(declarations),
                   "queued": len(builds) - len(merged), "filenames": statuses}
