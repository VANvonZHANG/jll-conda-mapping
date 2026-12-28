"""Track active seed filenames and one recent Linux build per package."""

import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from .conda import read_build
from .metadata import Listing
from .metadata_cache import lookup
from .observations import reason
from .project_locks import locked_build

API = "https://api.anaconda.org"
CHANNEL = "https://conda.anaconda.org/conda-forge/"
CHANNEL_READER_VERSION = 1
MAX_SIZE = 8_000_000


def valid_labels(labels):
    return isinstance(labels, list) and bool(labels) and all(isinstance(s, str) and s for s in labels)


def active_entries(name, known, fetch):
    index = json.loads(fetch(f"{API}/package/conda-forge/{name}"))
    if index["name"] != name or not index["files"]:
        raise ValueError(f"Invalid package index for {name}")
    seen = set()
    active = {}
    for entry in index["files"]:
        path = entry["basename"]
        if not path.startswith("linux-64/") or not path.endswith(".conda"):
            continue
        attrs = entry["attrs"]
        labels = entry["labels"]
        version, build = entry["version"], attrs["build"]
        if (path in seen or attrs["subdir"] != "linux-64"
                or path != f"linux-64/{name}-{version}-{build}.conda"
                or not all(re.fullmatch(r"[\w.+]+", token) for token in (version, build))
                or not valid_labels(labels)):
            raise ValueError(f"Invalid channel entry for {name}")
        seen.add(path)
        if "main" not in labels:
            continue
        if (not re.fullmatch(r"[a-f0-9]{64}", entry["sha256"])
                or type(entry["size"]) is not int or entry["size"] <= 0
                or not isinstance(attrs["depends"], list)
                or not all(isinstance(d, str) and d for d in attrs["depends"])):
            raise ValueError(f"Invalid build metadata for {path}")
        active[path] = entry
    if not seen:
        raise ValueError(f"No Linux channel records for {name}")
    for path in known.keys() - seen:
        version = known[path]["version"]
        release = json.loads(fetch(f"{API}/release/conda-forge/{name}/{version}"))
        files = release["distributions"]
        if not files or any(
            item["version"] != version
            or not item["basename"].partition("/")[2].startswith(f"{name}-{version}-")
            or not valid_labels(item["labels"])
            or item["basename"] == path and "main" in item["labels"]
            for item in files
        ):
            raise ValueError(f"Incomplete package index for {path}")
    return active


def _declaration(build, prior, reader, cache, full):
    if prior and prior["build"] != build:
        raise ValueError(f"Conflicting identity for {build['sha256']}")
    reusable = prior and "paths" in prior
    if reusable and not full:
        return prior
    result = reader(build, None if full else cache).result
    if not isinstance(result, Listing):
        return prior if reusable else {"build": build, "reason": reason(result.reason)}
    if reusable and prior["paths"] != result.paths:
        raise ValueError(f"Contradictory listing for {build['url']}")
    return {"build": build, "paths": result.paths}


def refresh_channel(seeds, previous, fetch, *, full=False, verify_archives=False, cache=None, reader=lookup):
    pinned = defaultdict(set)
    known = defaultdict(dict)
    declarations = previous.get("declarations", {})
    for item in seeds + previous["builds"] + list(declarations.values()):
        build = item["build"]
        path = build["url"].removeprefix(CHANNEL)
        known[build["name"]][path] = build
    for item in seeds:
        build = item["build"]
        pinned[build["name"]].add(build["url"].removeprefix(CHANNEL))
    verified = defaultdict(dict)
    if previous.get("reader_version") != CHANNEL_READER_VERSION:
        declarations = {}
    elif not (full and verify_archives):
        for item in previous["builds"]:
            build = item["build"]
            verified[build["name"]][build["url"].removeprefix(CHANNEL)] = item

    def refresh(name):
        entries = active_entries(name, known[name], fetch)
        selected = pinned[name] & entries.keys()
        recent = [(datetime.fromisoformat(e["upload_time"]), path)
                  for path, e in entries.items() if e["size"] <= MAX_SIZE]
        if recent:
            selected.add(max(recent)[1])
        reusable = {path: item["files"] for path, item in verified[name].items()
                    if path in entries and item["build"]["url"] == CHANNEL + path
                    and entries[path]["sha256"] == item["build"]["sha256"]}
        extras = reusable.keys() - pinned[name]
        if extras and not verify_archives and extras.isdisjoint(selected):
            selected.add(max((datetime.fromisoformat(entries[p]["upload_time"]), p) for p in extras)[1])
        results = []
        for path in sorted(selected):
            entry = entries[path]
            build = locked_build(CHANNEL + path, entry)
            digest = build["sha256"]
            depends = sorted(entry["attrs"]["depends"])
            if path in reusable:
                del build["size"]
                item = {"build": {**build, "depends": depends}, "files": reusable[path]}
            elif verify_archives:
                filename = path.removeprefix("linux-64/").removesuffix(".conda")
                item = read_build(filename, digest, fetch)
                if item["build"]["depends"] != depends:
                    raise ValueError(f"Inconsistent dependencies for {path}")
            else:
                item = _declaration(build, declarations.get(digest), reader, cache, full)
            results.append(item)
        return results

    with ThreadPoolExecutor(max_workers=4) as pool:
        items = [item for group in pool.map(refresh, sorted(pinned)) for item in group]
    if len({item["build"]["sha256"] for item in items}) != len(items):
        raise ValueError("Duplicate channel digest")
    return {
        "reader_version": CHANNEL_READER_VERSION,
        "builds": [item for item in items if "files" in item],
        "declarations": {item["build"]["sha256"]: item for item in items if "files" not in item},
    }
