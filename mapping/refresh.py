"""Prepare a complete mapping revision without changing the published files."""

import argparse
import json
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .julia import check_source
from .live_channel import refresh_channel
from .publish import ROOT, encode, views
from .registry import READER_VERSION, census, download, scan
from .selective_julia import selective

UNAVAILABLE = {"reason": "Declaration unavailable"}


def read_json(path):
    return json.loads(Path(path).read_text())


def next_general(previous, pins, revision, fetch):
    if not re.fullmatch("[a-f0-9]{40}", revision):
        raise ValueError("Expected a full General commit")
    packages = census(fetch(f"https://codeload.github.com/JuliaRegistries/General/tar.gz/{revision}"), pins)
    if not packages or any(row.get("reason") == "No version metadata" for row in packages.values()):
        raise ValueError("Incomplete General census")
    if packages == previous["packages"]:
        return previous
    return {"general_commit": revision, "packages": packages}


def check_scan(uuid, result, previous):
    if "reason" in result:
        raise ValueError(f"Failed scan for {uuid}: {result['reason']}")
    check_source(uuid, result["jll"])
    prior = previous["scans"].get(uuid, {}).get("jll")
    current = result["jll"]
    if (prior and previous.get("reader_version") == READER_VERSION
            and prior["source_tree"] == current["source_tree"] and prior != current):
        raise ValueError(f"Contradictory metadata for immutable tree of {uuid}")


def _select(pair):
    uuid, entry = pair
    result = selective({**entry, "uuid": uuid}, sizes=False)
    if "jll" in result:
        return uuid, {"jll": result["jll"]}
    reason = result["reason"]
    if reason == "HTTP 404" or reason.startswith("Missing "):
        return uuid, UNAVAILABLE
    raise ValueError(f"Failed scan for {uuid}: {reason}")


def update_scans(general, previous, fetch, *, full=False, verify_archives=False):
    reusable = not (full and verify_archives) and previous.get("reader_version") == READER_VERSION
    kept, changed = {}, {}
    for uuid, entry in general["packages"].items():
        if "version" not in entry:
            continue
        old = previous["scans"].get(uuid, {}).get("jll", {})
        identity = ("name", "version", "source_tree")
        if reusable and old.get("uuid") == uuid and all(old[k] == entry[k] for k in identity):
            kept[uuid] = {"jll": old}
        else:
            changed[uuid] = entry

    if verify_archives:
        delta, _ = scan({**general, "packages": changed}, None, fetch)
        results = delta["scans"]
    else:
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = dict(pool.map(_select, changed.items()))
    for uuid, result in results.items():
        if result != UNAVAILABLE:
            check_scan(uuid, result, previous)
    return {"general_commit": general["general_commit"], "reader_version": READER_VERSION,
            "scans": {**kept, **results}}


def outputs(general, scans, sample, channel):
    files = {
        "data/general.json": encode(general),
        "data/scans.json": encode(scans),
        "data/channel.json": encode(channel),
    }
    for name, blob in views(general, scans, sample, channel).items():
        files[str(ROOT / name)] = blob
    return files


def refresh(revision=None, *, full=False, verify_archives=False, cache=None, fetch=download):
    sample = read_json("sample/inputs.json")
    seeds = sample["builds"] + read_json("data/builds.json")["builds"]
    previous = read_json("data/general.json")
    old_scans = read_json("data/scans.json")
    channel = read_json("data/channel.json")
    if revision is None:
        revision = json.loads(fetch("https://api.github.com/repos/JuliaRegistries/General/commits/master"))["sha"]
    general = next_general(previous, sample["jlls"], revision, fetch)
    scans = update_scans(general, old_scans, fetch, full=full, verify_archives=verify_archives)
    updated = refresh_channel(seeds, channel, fetch, full=full, verify_archives=verify_archives, cache=cache)
    return outputs(general, scans, sample, updated)


def read_stage(root):
    files = {}
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a staging directory")
    for path in root.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("Unexpected file type in stage")
        if path.is_file():
            files[str(path.relative_to(root))] = path.read_bytes()
    return files


def stage(destination, files):
    destination = Path(destination)
    if any(Path(name).is_absolute() or ".." in Path(name).parts for name in files):
        raise ValueError("Expected relative metadata paths")
    if destination.exists():
        if read_stage(destination) == files:
            return
        raise FileExistsError(f"Choose a new staging directory: {destination}")
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        root = Path(scratch) / "snapshot"
        for name, blob in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(blob)
        root.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    parser.add_argument("--general-commit")
    parser.add_argument("--full", action="store_true", help="Recheck selected listings without the cache")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--cache", type=Path)
    mode.add_argument("--verify-archives", action="store_true", help="Allow full archive reads")
    args = parser.parse_args()
    files = refresh(args.general_commit, full=args.full, verify_archives=args.verify_archives, cache=args.cache)
    stage(args.destination, files)
    print(json.loads(files[str(ROOT / "coverage.json")]))
