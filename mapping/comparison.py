"""Compare Conda metadata reads with the verified, pinned project snapshot."""

import argparse
import hashlib
import json
import tempfile
from collections import Counter
from pathlib import Path

from .discovery import declared_matches, validate_declarations
from .generate import product_paths
from .observations import observations, reason
from .projects import ROOT, replay
from .publish import encode
from .refresh import read_json, stage


def baseline():
    snapshot = read_json(ROOT / "inputs.json")
    if snapshot["pins"] != read_json(ROOT / "pins.json"):
        raise ValueError("Project pins changed")
    verified = replay(snapshot)
    if encode(verified) != (ROOT / "report.json").read_bytes():
        raise ValueError("Verified project report differs from replay")
    return snapshot, verified


def _pass(builds, roots, readings, prior=None):
    listings, costs = readings
    validate_declarations(listings)
    if listings.keys() != builds.keys() or costs.keys() != builds.keys():
        raise ValueError("Expected one observation per locked build")
    records = {}
    for sha, listing in listings.items():
        cost = costs[sha]
        requests, size, hit = cost["requests"], cost["body_bytes"], cost["cache_hit"]
        if (cost.keys() != {"requests", "body_bytes", "cache_hit"} or type(hit) is not bool
                or any(type(n) is not int or n < 0 for n in (requests, size))):
            raise ValueError("Invalid transfer counters")
        cached = prior is not None and "paths" in prior[sha]
        if hit != cached or (hit and (requests or size or listing != prior[sha])):
            raise ValueError("Cache hit differs from first pass")
        legacy = builds[sha]["url"].endswith(".tar.bz2")
        if legacy:
            if requests or size or listing != {"reason": "Unsupported archive format"}:
                raise ValueError("Unexpected legacy archive read")
        elif not hit and (not requests and size or "paths" in listing and not size):
            raise ValueError("Missing transfer counters")
        if "paths" in listing:
            result = {"paths": {p: k for p, k in listing["paths"].items() if p in roots}}
        else:
            result = {"reason": reason(listing["reason"])}
        records[sha] = {**result, **cost}
    return records


def _traffic(builds, records):
    groups = {}
    for sha, record in records.items():
        build = builds[sha]
        fmt = "conda" if build["url"].endswith(".conda") else "tar.bz2"
        group = groups.setdefault(fmt, {
            "builds": 0, "locked_archive_bytes": 0, "requests": 0, "body_bytes": 0,
            "cache_hits": 0, "listed": 0, "failures": 0, "unchecked": Counter(),
        })
        group["builds"] += 1
        group["locked_archive_bytes"] += build["size"]
        group["requests"] += record["requests"]
        group["body_bytes"] += record["body_bytes"]
        group["cache_hits"] += record["cache_hit"]
        if "reason" in record:
            group["unchecked"][record["reason"]] += 1
            group["failures"] += fmt == "conda"
        else:
            group["listed"] += 1
    return groups


def _owners(snapshot, verified, records):
    projects = {}
    totals = Counter()
    for repo, project in verified["projects"].items():
        projects[repo] = {}
        for name, env in project["environments"].items():
            digests = snapshot["projects"][repo]["environments"][name]
            scope = {sha: records[sha] for sha in digests}
            counts = Counter(rows=len(env["rows"]), shared=0, verified_only=0, declared_only=0,
                             rows_with_declarations=0, unresolved=0, alternate_path_same_owner=0,
                             alternate_path_other_chain_owner=0)
            rows = []
            for row in env["rows"]:
                jll = snapshot["jlls"][row["source_tree"]]
                hits = declared_matches(jll, scope)
                owners = {(m["product"], m["path"], m["owner"]) for m in hits}
                selected = {(m["product"], m["path"], m["owner"]) for m in row.get("matches", [])}
                selected_owners = {(product, sha) for product, _, sha in selected}
                chain_owners = {(m["product"], hop["owner"]) for m in row.get("matches", [])
                                for hop in m["chain"]}
                other_owners = chain_owners - selected_owners
                counts["alternate_path_other_chain_owner"] += sum(
                    (product, sha) in other_owners for product, _, sha in owners - selected
                )
                counts["alternate_path_same_owner"] += sum(
                    (product, sha) in selected_owners for product, _, sha in owners - selected
                )
                counts["shared"] += len(selected & owners)
                counts["verified_only"] += len(selected - owners)
                counts["declared_only"] += len(owners - selected)
                counts["rows_with_declarations"] += bool(owners)
                counts["unresolved"] += "reason" in row
                if owners or selected or "reason" in row:
                    rows.append({
                        "name": row["name"], "source_tree": row["source_tree"],
                        "callers": row["callers"], "verified_coverage": row["coverage"],
                        "reason": row.get("reason"), "declared": [
                            {**hit, "selected_in_baseline": (hit["product"], hit["path"], hit["owner"]) in selected}
                            for hit in hits
                        ],
                        "verified_only": [
                            {"product": product, "path": path, "owner": sha}
                            for product, path, sha in sorted(selected - owners)
                        ],
                    })
            projects[repo][name] = {
                "totals": counts, "rows": rows,
                "unchecked_builds": sorted(sha for sha, value in scope.items() if "reason" in value),
            }
            totals.update(counts)
    return {"projects": projects, "totals": totals}


def compare(snapshot, verified, cold, warm):
    roots = {path for jll in snapshot["jlls"].values() for product in jll["products"]
             for _, path in product_paths(product)}
    builds = snapshot["builds"]
    first = _pass(builds, roots, cold)
    second = _pass(builds, roots, warm, prior=cold[0])
    inputs = {"baseline_sha256": verified["inputs_sha256"], "cold": first, "warm": second}
    report = {
        "inputs_sha256": hashlib.sha256(encode(inputs)).hexdigest(),
        "baseline": verified["totals"],
        "traffic": {"cold": _traffic(builds, first), "warm": _traffic(builds, second)},
        "cold": _owners(snapshot, verified, first),
        "archive_verification": "unchecked", "binary": "unchecked", "approval": "unchecked",
        "runtime": "unchecked", "measured_savings_bytes": None,
    }
    warm_matches = _owners(snapshot, verified, second)
    report["warm"] = {"totals": warm_matches["totals"], "same_as_cold": warm_matches == report["cold"]}
    if warm_matches != report["cold"]:
        report["warm"]["projects"] = warm_matches["projects"]
    return {"inputs.json": encode(inputs), "report.json": encode(report)}


def _readings(records):
    listings, costs = {}, {}
    for sha, entry in records.items():
        data = entry.copy()
        costs[sha] = {key: data.pop(key) for key in ("requests", "body_bytes", "cache_hit")}
        listings[sha] = data
    return listings, costs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", type=Path, metavar="DEST",
                        help="Measure two metadata passes with a fresh, temporary cache")
    args = parser.parse_args()
    snapshot, verified = baseline()
    if args.collect:
        with tempfile.TemporaryDirectory() as cache:
            cold = observations(snapshot["builds"], Path(cache))
            warm = observations(snapshot["builds"], Path(cache))
        files = compare(snapshot, verified, cold, warm)
        stage(args.collect, files)
    else:
        root = ROOT / "comparison"
        inputs = read_json(root / "inputs.json")
        files = compare(snapshot, verified, _readings(inputs["cold"]), _readings(inputs["warm"]))
        if any((root / name).read_bytes() != data for name, data in files.items()):
            raise ValueError("Comparison differs from replay")
    report = json.loads(files["report.json"])
    summary = {label: report[label]["totals"] for label in ("cold", "warm")}
    print(json.dumps({"traffic": report["traffic"], **summary}, indent=2))


if __name__ == "__main__":
    main()
