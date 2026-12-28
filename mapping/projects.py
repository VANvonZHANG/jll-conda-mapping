"""Replay product ownership in the environments selected by pinned project locks."""

import argparse
import hashlib
import json
import time
from collections import Counter
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError

from .generate import match_product, product_names, product_paths
from .observations import observations
from .project_conda import inventories
from .project_julia import declarations
from .project_locks import locks
from .publish import encode
from .refresh import read_json, stage
from .registry import download
from .selective_julia import selective

ROOT = Path("projects")


def fetch_source(url):
    for attempt in range(3):
        try:
            return download(url)
        except (OSError, HTTPException) as error:
            if isinstance(error, HTTPError):
                error.close()
                if error.code < 500 and error.code != 429:
                    raise
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def collect(pins, fetch=fetch_source):
    snapshot = locks(pins, fetch)
    jlls = declarations(snapshot.pop("packages"), fetch)
    roots = {path for jll in jlls.values() for p in jll["products"] for _, path in product_paths(p)}
    files = inventories(snapshot["builds"], roots, fetch)
    for digest, build in snapshot["builds"].items():
        build["files"] = files[digest]
    return {**snapshot, "jlls": jlls, "pins": pins}


def collect_metadata(pins, prior, cache=None, *, fetch=fetch_source):
    snapshot = locks(pins, fetch)
    results = {}
    for tree, entry in snapshot.pop("packages").items():
        old = prior.get(tree, {})
        if entry.items() <= old.items():
            results[tree] = {"jll": old}
        else:
            results[tree] = selective(entry)
    listings, _ = observations(snapshot["builds"], cache)
    return {**snapshot, "scans": results}, listings


def environment(builds, digests):
    files, owners, conflicts = {}, {}, set()
    packages = set()
    for digest in digests:
        build = builds[digest]
        if build["sha256"] != digest or build["name"] in packages:
            raise ValueError("Invalid or duplicate locked build")
        packages.add(build["name"])
        for path, entry in build["files"].items():
            if path in owners:
                conflicts.add(path)
            files[path] = entry
            owners[path] = digest
    for path in conflicts:
        del files[path]
    return files, owners, sorted(conflicts)


def check(jll, files, owners):
    names = product_names(jll)
    if not names or "unresolved" in jll:
        return {"coverage": "unchecked", "reason": jll.get("unresolved", "No products")}
    matches = [m for p in jll["products"] if (m := match_product(p, files, owners))]
    missing = sorted(names - {m["product"] for m in matches})
    coverage = "partial" if missing else "complete"
    return {"coverage": coverage if matches else "none", "matches": matches, "missing": missing}


def totals(rows, jlls):
    counts = Counter(row["coverage"] for row in rows)
    sizes = {}
    for row in rows:
        if row["coverage"] != "complete":
            continue
        jll = jlls[row["source_tree"]]
        tree = jll["artifact_tree"]
        size = jll.get("archive", {}).get("bytes")
        if size is not None and (type(size) is not int or size <= 0):
            raise ValueError("Invalid archive size")
        if sizes.setdefault(tree, size) != size:
            sizes[tree] = None
    return {
        "external_jlls": len(rows),
        "candidates": counts["partial"] + counts["complete"],
        "complete": counts["complete"], "partial": counts["partial"],
        "no_match": counts["none"], "unchecked": counts["unchecked"],
        "candidate_trees": len(sizes),
        "candidate_archive_bytes": sum(n for n in sizes.values() if n is not None),
        "unknown_size_trees": sorted(tree for tree, n in sizes.items() if n is None),
        "confirmed_approvals": 0, "approval_unchecked": len(rows),
        "confirmed_usable": 0, "runtime_unchecked": len(rows),
        "measured_savings_bytes": None,
    }


def replay(snapshot):
    projects, jlls = snapshot["projects"], snapshot["jlls"]
    if projects.keys() != snapshot["pins"].keys():
        raise ValueError("Project set differs from pins")
    all_rows, reports = [], {}
    for repo, project in sorted(projects.items()):
        environments = {}
        for name, digests in sorted(project["environments"].items()):
            files, owners, conflicts = environment(snapshot["builds"], digests)
            rows = []
            for tree, callers in project["jlls"].items():
                jll = jlls[tree]
                if jll["source_tree"] != tree:
                    raise ValueError("Mismatched JLL tree")
                rows.append({
                    "name": jll["name"], "version": jll["version"], "source_tree": tree,
                    "callers": callers, "artifact_tree": jll.get("artifact_tree"),
                    **check(jll, files, owners),
                })
            environments[name] = {
                "totals": totals(rows, jlls), "conflicting_paths": conflicts,
                "rows": sorted(rows, key=lambda r: r["name"]),
            }
            all_rows.extend(rows)
        reports[repo] = {
            "commit": snapshot["pins"][repo]["commit"], "environments": environments,
            "without_source_tree": project["bundled"],
        }
    providers = {
        hop["owner"] for row in all_rows for match in row.get("matches", []) for hop in match["chain"]
    }
    return {
        "inputs_sha256": hashlib.sha256(encode(snapshot)).hexdigest(),
        "providers": {key: snapshot["builds"][key]["url"] for key in providers},
        "approval": "Unchecked. This snapshot has no signed review inventory.",
        "runtime": "Unchecked. No project workloads ran.",
        "totals": totals(all_rows, jlls), "projects": reports,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", type=Path, metavar="DEST",
                        help="Read pinned upstream sources and stage metadata in a new directory")
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--verify-archives", action="store_true",
                        help="Fetch complete archives and rebuild verified product coverage")
    args = parser.parse_args()
    if not args.collect and (args.verify_archives or args.cache):
        parser.error("Online options require --collect")
    if args.verify_archives and args.cache:
        parser.error("--cache stores declarations only")
    pins = read_json(ROOT / "pins.json")
    if args.collect and not args.verify_archives:
        previous = ROOT / "inputs.json"
        prior = read_json(previous)["jlls"] if previous.exists() else {}
        identities, listings = collect_metadata(pins, prior, args.cache)
        stage(args.collect, {
            "pins.json": encode(pins), "identities.json": encode(identities),
            "declarations.json": encode(listings),
        })
        print(json.dumps({
            "builds": len(listings), "unchecked": sum("reason" in row for row in listings.values()),
            "jlls": len(identities["scans"]),
            "unavailable_jlls": sum("reason" in row for row in identities["scans"].values()),
        }))
        return
    if args.collect:
        snapshot = collect(pins)
        report = replay(snapshot)
        stage(args.collect, {
            "pins.json": encode(pins), "inputs.json": encode(snapshot), "report.json": encode(report),
        })
    else:
        snapshot = read_json(ROOT / "inputs.json")
        if snapshot["pins"] != pins:
            raise ValueError("Inputs differ from project pins")
        report = replay(snapshot)
        if encode(report) != (ROOT / "report.json").read_bytes():
            raise ValueError("Project report differs from replay")
    print(json.dumps(report["totals"], indent=2))


if __name__ == "__main__":
    main()
