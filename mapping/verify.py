"""Check the complete staged revision against the trusted rules and sample."""

import argparse
import json
import re
from pathlib import Path

from jsonschema import Draft202012Validator

from .discovery import validate_declarations
from .live_channel import CHANNEL, CHANNEL_READER_VERSION
from .observations import reason
from .project_locks import locked_build
from .refresh import UNAVAILABLE, check_scan, outputs, read_json, read_stage
from .registry import READER_VERSION


def check_scans(general, snapshot, pins):
    if (general.keys() != {"general_commit", "packages"} or not general["packages"]
            or snapshot.keys() != {"general_commit", "scans", "reader_version"}
            or snapshot["reader_version"] != READER_VERSION):
        raise ValueError("Unexpected registry inputs or reader version")
    allowed = {(j["uuid"], j["version"], j["source_tree"]) for j in pins}
    previous = read_json("data/scans.json")
    selected = set()
    for uuid, entry in general["packages"].items():
        name = entry["name"]
        if (not re.fullmatch(r"[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}", uuid)
                or not re.fullmatch(r"[A-Za-z0-9_]+_jll", name)
                or not re.fullmatch(rf"jll/[A-Za-z0-9_]+/{name}", entry["path"])):
            raise ValueError(f"Invalid registry identity for {uuid}")
        if "version" not in entry:
            if (entry.keys() != {"name", "path", "reason"}
                    or entry["reason"] != "No non-yanked stable release"):
                raise ValueError(f"Unexpected missing version for {uuid}")
            continue
        if (entry.keys() - {"name", "path", "version", "source_tree", "pinned_trees"}
                or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:\+[0-9]+)?", entry["version"])):
            raise ValueError(f"Unexpected release metadata for {uuid}")
        for version, tree in entry.get("pinned_trees", {}).items():
            if (uuid, version, tree) not in allowed:
                raise ValueError(f"Unknown historical pin for {uuid}")
        selected.add(uuid)
        result = snapshot["scans"].get(uuid, {})
        if not re.fullmatch("[a-f0-9]{40}", entry["source_tree"]):
            raise ValueError("Invalid source tree")
        if result == UNAVAILABLE:
            old = previous["scans"].get(uuid, {}).get("jll", {})
            if old.get("source_tree") == entry["source_tree"]:
                raise ValueError("Missing earlier verified declaration")
            continue
        source = f"https://storage.julialang.net/package/{uuid}/{entry['source_tree']}"
        if result.keys() != {"jll"} or result["jll"].get("source_url") != source:
            raise ValueError(f"Missing or inconsistent scan for {uuid}")
        check_scan(uuid, result, previous)
    if selected != snapshot["scans"].keys():
        raise ValueError("Unexpected scan outside the active selection")


def check_channel(channel, seeds, *, verify_archives=False):
    if (channel.keys() - {"declarations"} != {"builds", "reader_version"} or not isinstance(channel["builds"], list)
            or channel["reader_version"] != CHANNEL_READER_VERSION):
        raise ValueError("Unexpected channel inputs or reader version")
    schema = read_json("schema/candidates-v1.json")
    validate = Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/build"}).validate
    paths = {item["build"]["url"] for item in seeds}
    names = {item["build"]["name"] for item in seeds}
    previous = read_json("data/channel.json")
    known = {item["build"]["sha256"]: item for item in previous["builds"]
             if previous["reader_version"] == CHANNEL_READER_VERSION}
    seen, extra, digests = set(), set(), set()
    for item in channel["builds"]:
        if item.keys() != {"build", "files"}:
            raise ValueError("Unexpected inventory fields")
        build = item["build"]
        validate(build)
        name = build["name"]
        url = f"{CHANNEL}linux-64/{name}-{build['version']}-{build['build']}.conda"
        if name not in names or url != build["url"] or url in seen:
            raise ValueError(f"Unexpected build identity for {name}")
        digest = build["sha256"]
        if digest in known and item["files"] != known[digest]["files"]:
            raise ValueError(f"Contradictory inventory for immutable archive of {name}")
        reusable = digest in known and known[digest]["build"]["url"] == url
        if digest in digests or not (reusable or verify_archives):
            raise ValueError("Unexpected verified archive")
        digests.add(digest)
        seen.add(url)
        if url not in paths:
            if name in extra:
                raise ValueError(f"Multiple additional builds for {name}")
            extra.add(name)
        for path, metadata in item["files"].items():
            if ("\\" in path or any(part in ("", ".", "..") for part in path.split("/"))
                    or not path.isprintable()):
                raise ValueError("Invalid inventory path")
            if metadata.keys() == {"executable"} and type(metadata["executable"]) is bool:
                continue
            target = metadata.get("link_target")
            if (metadata.keys() != {"link_target"} or not isinstance(target, str)
                    or not target or not target.isprintable()):
                raise ValueError("Invalid inventory entry")

    declared_extra = set()
    for digest, item in channel.get("declarations", {}).items():
        build = item["build"]
        url = build["url"]
        if (build != locked_build(url, build) or digest != build["sha256"] or digest in digests or digest in known
                or build["name"] not in names or not url.startswith(CHANNEL + "linux-64/")
                or not url.endswith(".conda") or url in seen):
            raise ValueError("Invalid declared build")
        seen.add(url)
        if url not in paths:
            if build["name"] in declared_extra:
                raise ValueError("Multiple additional declarations")
            declared_extra.add(build["name"])
        record = {k: v for k, v in item.items() if k != "build"}
        validate_declarations({digest: record})
        if "reason" in record and record["reason"] != reason(record["reason"]):
            raise ValueError("Unknown listing status")
        old = previous.get("declarations", {}).get(digest)
        if old and "paths" in old and old != item:
            raise ValueError("Changed immutable listing")


def verify_stage(root, *, verify_archives=False):
    files = read_stage(root)
    general = json.loads(files["data/general.json"])
    snapshot = json.loads(files["data/scans.json"])
    channel = json.loads(files["data/channel.json"])
    sample = read_json("sample/inputs.json")
    check_scans(general, snapshot, sample["jlls"])
    check_channel(channel, sample["builds"] + read_json("data/builds.json")["builds"],
                  verify_archives=verify_archives)
    expected = outputs(general, snapshot, sample, channel)
    if expected != files:
        raise ValueError("Stage differs from the complete offline replay")
    return expected


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", type=Path)
    parser.add_argument("--verify-archives", action="store_true",
                        help="Accept new inventories from an explicit full collection")
    args = parser.parse_args()
    print(f"Verified {len(verify_stage(args.stage, verify_archives=args.verify_archives))} metadata files")
