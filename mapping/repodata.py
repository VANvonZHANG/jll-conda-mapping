import re
from typing import NamedTuple

import ijson
from ijson.common import ObjectBuilder

_TABLES = {"packages": "tar.bz2", "packages.conda": "conda"}
_FIELDS = {"info", "repodata_version", "removed", *_TABLES}
_FILENAME = re.compile(r"([a-z0-9_.-]+)-([A-Za-z0-9_.+!]+)-([A-Za-z0-9_.*+ ]+)\.(conda|tar\.bz2)")
_SHA256 = re.compile("[a-f0-9]{64}")
_REVOKED = re.compile(r"package_has_been_revoked(?:$|[\s=<>!~])")


class _Archive(NamedTuple):
    revoked: bool
    sha256: str | None
    size: int | None
    timestamp: int | None


class _Unique(dict):
    def __setitem__(self, key, value):
        if key in self:
            raise ValueError(f"Duplicate repodata key: {key}")
        super().__setitem__(key, value)


def _keys(events):
    if next(events)[0] != "start_map":
        raise ValueError("Expected a repodata object")
    for event, key in events:
        if event == "end_map":
            return
        if event != "map_key":
            raise ValueError("Expected an object key")
        yield key


def _value(events):
    builder = ObjectBuilder(map_type=_Unique)
    depth = 0
    for event, value in events:
        builder.event(event, value)
        if event in ("start_map", "start_array"):
            depth += 1
        elif event in ("end_map", "end_array"):
            depth -= 1
        if depth == 0:
            return builder.value
    raise ValueError("Missing repodata value")


def identity(filename):
    match = _FILENAME.fullmatch(filename) if isinstance(filename, str) else None
    if not match or not match[3].strip():
        raise ValueError("Invalid archive filename")
    return match.groups()


def _table(events, fmt):
    records = {}
    for filename in _keys(events):
        name, version, build, suffix = identity(filename)
        row = _value(events)
        stem = filename.removesuffix("." + fmt)
        if (suffix != fmt or stem in records or not isinstance(row, dict)
                or row.get("subdir") != "linux-64" or row.get("name") != name
                or row.get("version") != version or row.get("build") != build):
            raise ValueError(f"Inconsistent or duplicate archive: {filename}")
        size = row.get("size")
        if "size" in row and (type(size) is not int or size <= 0):
            raise ValueError(f"Invalid archive size: {filename}")
        if "sha256" in row and (not isinstance(row["sha256"], str) or not _SHA256.fullmatch(row["sha256"])):
            raise ValueError(f"Invalid archive digest: {filename}")
        revoked = row.get("revoked", False)
        depends = row.get("depends", [])
        if (type(revoked) is not bool or not isinstance(depends, list)
                or not all(isinstance(d, str) and d.strip() for d in depends)):
            raise ValueError(f"Invalid revocation metadata: {filename}")
        revoked = revoked or any(_REVOKED.match(d.lstrip()) for d in depends)
        timestamp = row.get("timestamp")
        if timestamp is not None and (type(timestamp) is not int or timestamp < 0):
            raise ValueError(f"Invalid archive timestamp: {filename}")
        records[stem] = _Archive(revoked, row.get("sha256"), size, timestamp)
    return records


def _active(records, removed):
    stats = dict(rows=len(records), removed=len(removed), removed_rows=0, revoked=0,
                 missing_sha256=0, missing_size=0, incomplete=0, known_archive_bytes=0)
    stems = set()
    for stem, row in records.items():
        if stem in removed:
            stats["removed_rows"] += 1
        elif row.revoked:
            stats["revoked"] += 1
        else:
            stems.add(stem)
            stats["missing_sha256"] += row.sha256 is None
            stats["missing_size"] += row.size is None
            stats["incomplete"] += row.sha256 is None or row.size is None
            stats["known_archive_bytes"] += row.size or 0
    return stats, stems


def summarize(stream, *, archives=None):
    """Read decompressed repodata once. Each release counts modern-only, legacy-only, then dual builds."""
    events = ijson.basic_parse(stream)
    data = {}
    try:
        for key in _keys(events):
            if key in data or key not in _FIELDS:
                raise ValueError(f"Duplicate or unsupported repodata field: {key}")
            data[key] = _table(events, _TABLES[key]) if key in _TABLES else _value(events)
        if next(events, None) is not None:
            raise ValueError("Unexpected trailing data")
    except (ijson.JSONError, StopIteration) as error:
        raise ValueError("Malformed repodata JSON") from error
    if (data.keys() != _FIELDS or not isinstance(data["info"], dict)
            or data["info"].get("subdir") != "linux-64" or not isinstance(data["removed"], list)
            or type(data["repodata_version"]) is not int or data["repodata_version"] != 1):
        raise ValueError("Expected a full linux-64 repodata v1 index")

    removed = {fmt: set() for fmt in _TABLES.values()}
    for filename in data["removed"]:
        *_, fmt = identity(filename)
        removed[fmt].add(filename.removesuffix("." + fmt))

    formats, active = {}, {}
    for key, fmt in _TABLES.items():
        records = data.pop(key)
        formats[fmt], active[fmt] = _active(records, removed[fmt])
        if archives is not None:
            for stem, row in records.items():
                archives[f"{stem}.{fmt}"] = "revoked" if row.revoked else [row.sha256, row.size, row.timestamp]
            for stem in removed[fmt]:
                archives[f"{stem}.{fmt}"] = "removed"
        del records
    releases = {}
    modern, legacy = active["conda"], active["tar.bz2"]
    for stem in modern | legacy:
        name, version, _ = stem.rsplit("-", 2)
        counts = releases.setdefault(name, {}).setdefault(version, [0, 0, 0])
        if stem in modern and stem in legacy:
            counts[2] += 1
        elif stem in modern:
            counts[0] += 1
        else:
            counts[1] += 1
    return {"releases": releases, "formats": formats}
