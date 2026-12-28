"""Enumerate a General revision and scan its newest stable JLL trees."""

import argparse
import io
import json
import re
import tarfile
import time
import tomllib
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from jsonschema import Draft202012Validator, ValidationError

from .julia import check_source, read_tree

READER_VERSION = 1


def latest(versions):
    releases = {}
    for version, info in versions.items():
        match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:\+(\d+))?", version)
        if match and not info.get("yanked", False):
            key = tuple(map(int, match.groups(default="0")))
            releases[key] = {"version": version, "source_tree": info["git-tree-sha1"]}
    if not releases:
        return {"reason": "No non-yanked stable release"}
    return releases[max(releases)]


def census(archive, pins=()):
    wanted = {(j['version'], j['source_tree']) for j in pins}
    versions = {}
    packages = {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r|gz") as registry:
        for member in registry:
            path = member.name.partition("/")[2]
            if not member.isfile():
                continue
            if path == "Registry.toml":
                packages = tomllib.load(registry.extractfile(member))["packages"]
            elif path.startswith("jll/") and path.endswith("/Versions.toml"):
                table = tomllib.load(registry.extractfile(member))
                selection = latest(table)
                retained = {v: info["git-tree-sha1"] for v, info in table.items()
                            if not info.get("yanked") and (v, info["git-tree-sha1"]) in wanted}
                if retained:
                    selection["pinned_trees"] = retained
                versions[path.removesuffix("/Versions.toml")] = selection
    if not packages:
        raise ValueError("Missing General package list")
    return {
        uuid: {**package, **versions.get(package["path"], {"reason": "No version metadata"})}
        for uuid, package in sorted(packages.items()) if package["name"].endswith("_jll")
    }


def download(url):
    request = Request(url, headers={"User-Agent": "jll-conda-mapping/0.2"})
    with urlopen(request, timeout=30) as response:
        return response.read()


def jll_validator():
    schema = json.loads(Path("schema/candidates-v1.json").read_text())
    return Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/jll"})


def scan(inventory, limit, fetch=download):
    validator = jll_validator()
    selected = [(k, v) for k, v in sorted(inventory["packages"].items()) if "version" in v]

    def inspect(pair):
        uuid, entry = pair
        size = 0

        def measure(url):
            nonlocal size
            payload = fetch(url)
            size += len(payload)
            return payload

        try:
            jll = read_tree(uuid, entry, measure)
            validator.validate(jll)
            return uuid, {"jll": jll}, size
        except HTTPError as error:
            error.close()
            reason = f"HTTP {error.code}"
        except (URLError, OSError, EOFError, tarfile.TarError, ValueError, KeyError, ValidationError) as error:
            reason = type(error).__name__
        return uuid, {"reason": reason}, size

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(inspect, selected[:limit]))
    return {
        "general_commit": inventory["general_commit"],
        "reader_version": READER_VERSION,
        "scans": {uuid: result for uuid, result, _ in results},
    }, sum(size for _, _, size in results)


def write_report(path, data, requests, transferred, start):
    blob = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()
    git_blob = f"blob {len(blob)}\0".encode() + blob
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)
    print(json.dumps({
        "requests": requests, "download_bytes": transferred, "json_bytes": len(blob),
        "loose_blob_estimate": len(zlib.compress(git_blob, 1)),
        "elapsed_seconds": round(time.monotonic() - start, 3),
        "failures": sum("reason" in row for row in data.get("scans", {}).values()),
    }))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["census", "scan"])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify-archives", action="store_true", help="Allow full source tree downloads")
    args = parser.parse_args()
    if args.operation == "scan" and not args.verify_archives:
        parser.error("Use refresh for selective reads or scan --verify-archives to rebuild from source archives")
    start = time.monotonic()
    path = Path("data/general.json")
    if args.operation == "census":
        commit = json.loads(path.read_text())["general_commit"]
        pins = json.loads(Path("sample/inputs.json").read_text())["jlls"]
        raw = download(f"https://codeload.github.com/JuliaRegistries/General/tar.gz/{commit}")
        data = {"general_commit": commit, "packages": census(raw, pins)}
        write_report(args.output or path, data, 1, len(raw), start)
    else:
        if args.limit is not None and (args.limit < 1 or not args.output or
                                       args.output.resolve() == Path("data/scans.json").resolve()):
            parser.error("A bounded scan requires a positive limit and a separate --output")
        data, size = scan(json.loads(path.read_text()), args.limit)
        output = args.output or Path("data/scans.json")
        if output.resolve() == Path("data/scans.json").resolve():
            for uuid, result in data["scans"].items():
                if "reason" in result:
                    raise ValueError(f"Incomplete scan for {uuid}. Use --output for diagnostics")
                check_source(uuid, result["jll"])
        write_report(output, data, len(data["scans"]), size, start)


if __name__ == "__main__":
    main()
