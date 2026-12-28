"""Prepare a complete mapping revision without changing the published files."""

import argparse
import json
import re
import tempfile
from pathlib import Path

from .live_channel import CHANNEL_READER_VERSION, refresh_builds
from .publish import ROOT, encode, views
from .registry import READER_VERSION, census, download, scan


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
    failure = result["jll"].get("unresolved")
    if failure in {"Invalid package archive", "Project identity differs from General",
                   "Missing or invalid project identity", "Unsupported package metadata entry"}:
        raise ValueError(f"{uuid}: {failure}")
    prior = previous["scans"].get(uuid, {}).get("jll")
    current = result["jll"]
    if (prior and previous.get("reader_version") == READER_VERSION
            and prior["source_tree"] == current["source_tree"] and prior != current):
        raise ValueError(f"Contradictory metadata for immutable tree of {uuid}")


def update_scans(general, previous, fetch, *, full=False):
    reusable = not full and previous.get("reader_version") == READER_VERSION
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

    delta, _ = scan({**general, "packages": changed}, None, fetch)
    for uuid, result in delta["scans"].items():
        check_scan(uuid, result, previous)
    return {**delta, "scans": {**kept, **delta["scans"]}}


def outputs(general, scans, sample, channel):
    files = {
        "data/general.json": encode(general),
        "data/scans.json": encode(scans),
        "data/channel.json": encode(channel),
    }
    for name, blob in views(general, scans, sample, channel).items():
        files[str(ROOT / name)] = blob
    return files


def refresh(revision=None, *, full=False, fetch=download):
    sample = read_json("sample/inputs.json")
    seeds = sample["builds"] + read_json("data/builds.json")["builds"]
    previous = read_json("data/general.json")
    old_scans = read_json("data/scans.json")
    channel = read_json("data/channel.json")
    if revision is None:
        revision = json.loads(fetch("https://api.github.com/repos/JuliaRegistries/General/commits/master"))["sha"]
    general = next_general(previous, sample["jlls"], revision, fetch)
    scans = update_scans(general, old_scans, fetch, full=full)
    rebuild = full or channel.get("reader_version") != CHANNEL_READER_VERSION
    builds = refresh_builds(seeds, channel["builds"], fetch, full=rebuild)
    return outputs(general, scans, sample, {"builds": builds, "reader_version": CHANNEL_READER_VERSION})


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
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    files = refresh(args.general_commit, full=args.full)
    stage(args.destination, files)
    print(json.loads(files[str(ROOT / "coverage.json")]))
