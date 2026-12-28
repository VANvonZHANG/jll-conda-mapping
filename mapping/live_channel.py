"""Track active seed filenames and one recent Linux build per package."""

import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from .conda import read_build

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


def refresh_builds(seeds, previous, fetch, *, full=False):
    pinned = defaultdict(set)
    known = defaultdict(dict)
    for item in seeds + previous:
        build = item["build"]
        path = build["url"].removeprefix(CHANNEL)
        known[build["name"]][path] = build
    for item in seeds:
        build = item["build"]
        pinned[build["name"]].add(build["url"].removeprefix(CHANNEL))
    cached = {} if full else {item["build"]["sha256"]: item for item in previous}

    def refresh(name):
        entries = active_entries(name, known[name], fetch)
        selected = pinned[name] & entries.keys()
        recent = [(datetime.fromisoformat(e["upload_time"]), path)
                  for path, e in entries.items() if e["size"] <= MAX_SIZE]
        if recent:
            selected.add(max(recent)[1])
        results = []
        for path in sorted(selected):
            entry = entries[path]
            digest = entry["sha256"]
            depends = sorted(entry["attrs"]["depends"])
            prior = cached.get(digest)
            if prior and prior["build"]["url"] == CHANNEL + path:
                identity = {
                    "name": name, "version": entry["version"], "build": entry["attrs"]["build"],
                    "subdir": "linux-64", "channel": "conda-forge", "sha256": digest,
                    "url": CHANNEL + path, "depends": depends,
                }
                item = {"build": identity, "files": prior["files"]}
            else:
                filename = path.removeprefix("linux-64/").removesuffix(".conda")
                item = read_build(filename, digest, fetch)
                if item["build"]["depends"] != depends:
                    raise ValueError(f"Inconsistent dependencies for {path}")
            results.append(item)
        return results

    with ThreadPoolExecutor(max_workers=4) as pool:
        builds = [item for group in pool.map(refresh, sorted(pinned)) for item in group]
    if len({item["build"]["sha256"] for item in builds}) != len(builds):
        raise ValueError("Duplicate channel digest")
    return builds
