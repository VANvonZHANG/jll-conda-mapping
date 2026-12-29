"""Replay the frozen Linux path survey without downloading or executing packages."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from .coverage import declarations
from .generate import product_names, product_paths
from .metadata import valid_declaration
from .priority import pinned_products
from .providers import ProviderIndex
from .publish import encode
from .refresh import read_json
from .select_builds import compact, digest, load_selection

ROOT = Path("survey")


def same_name(jll):
    return jll["name"].removesuffix("_jll").lower()


def query_paths(targets, frozen, names):
    """Only these paths were retained from the original manifests."""
    scans = frozen["scans"]
    expected = {uid for uid, scan in scans.items() if same_name(scan["jll"]) in names}
    if targets.keys() != expected:
        raise ValueError("Survey cohort differs from the frozen name intersection")
    paths = {path for scan in scans.values() for product in scan["jll"]["products"]
             for _, path in product_paths(product)}
    for uid, target in targets.items():
        original = scans[uid]["jll"]
        if any(target[k] != original[k] for k in ("name", "source_tree")):
            raise ValueError("Survey target differs from frozen General tree")
        groups = target["groups"]
        if original["products"] and [g["products"] for g in groups] != [original["products"]]:
            raise ValueError("Survey replaced a known product declaration")
        seen = set()
        for group in groups:
            tags = group["artifacts"].keys()
            if not tags or seen.intersection(tags) or any(
                    tag != "any" and not tag.startswith("x86_64-linux-gnu") for tag in tags):
                raise ValueError("Invalid or repeated artifact variant")
            seen.update(tags)
            product_names(group)
            for product in group["products"]:
                if "/" in product.get("soname", "") or not valid_declaration(product["path"], "hardlink"):
                    raise ValueError("Expected a relative path and a bare SONAME")
                paths.update(path for _, path in product_paths(product))
    return paths


def projections(builds, listings, wanted):
    rows = {}
    for sha, row in listings.items():
        build = builds[sha]
        if not build["recent"] or not build["url"].endswith(".conda"):
            raise ValueError("Expected a recent modern build")
        paths = row["paths"]
        if (row["stage"] not in {"same", "alternate"} or not paths.keys() <= wanted
                or len(paths) > row["entries"] or "directory" in paths.values()):
            raise ValueError("Invalid manifest projection")
        rows[sha] = {"paths": paths}
    return rows


def split_cover(required, hits, builds):
    """Find a witness for one variant, allowing at most one build of each package."""
    owners = {p: [sha for sha in hits if p in hits[sha]] for p in required}

    def search(missing, used):
        if not missing:
            return []
        product = min(missing, key=lambda p: (len(owners[p]), p))
        for sha in owners[product]:
            name = builds[sha]["name"]
            if name not in used:
                rest = search(missing - hits[sha].keys(), used | {name})
                if rest is not None:
                    return [sha, *rest]
        return None

    return search(required, set())


def example(group, hits, builds, same):
    required = product_names(group)
    best = min(hits, key=lambda sha: (
        -len(hits[sha]), -sum(h["via"] == "path" for h in hits[sha].values()),
        -(builds[sha]["timestamp"] or 0), sha))
    chosen = [best]
    status = "partial"
    if hits[best].keys() == required:
        status = "single"
    elif not same and (cover := split_cover(required, hits, builds)):
        status, chosen = "split", cover
    rank = (status == "single", status == "split", len(hits[best]) / len(required), len(hits[best]))
    return rank, {
        "status": status, "artifacts": group["artifacts"], "required": len(required),
        "builds": {sha: {**{k: builds[sha][k] for k in ("name", "version", "build")},
                         "matched": hits[sha]} for sha in chosen},
        "missing": sorted(required.difference(*(hits[s] for s in chosen))),
    }


def classify(target, index, builds, same_builds):
    groups = [g for g in target["groups"] if g["products"]]
    if not groups:
        return {"status": "no_products" if target["groups"] else "no_artifact"}
    if not same_builds:
        return {"status": "legacy_only"}

    matches = []
    excluded = {}
    for group in groups:
        owners = defaultdict(dict)
        for hit in index.matches(group):
            sha = hit["owner"]
            provider = builds[sha]["name"]
            if provider == same_name(target) and sha not in same_builds:
                continue
            if (target["name"], provider, hit["path"]) == ("louvain_jll", "imagemagick", "bin/convert"):
                excluded[sha] = {"name": provider, "path": hit["path"],
                                 "reason": "Image conversion command, unrelated to Louvain graph clustering"}
                continue
            # ProviderIndex returns the declared path before any SONAME alias.
            owners[sha].setdefault(hit["product"], {k: hit[k] for k in ("path", "via", "path_type")})
        matches.append((group, owners))

    same = any(sha in same_builds for _, owners in matches for sha in owners)
    candidates = set()
    examples = []
    for group, owners in matches:
        hits = {sha: row for sha, row in owners.items() if (sha in same_builds) == same}
        if not hits:
            continue
        candidates.update(builds[sha]["name"] for sha in hits)
        examples.append(example(group, hits, builds, same))
    result = {"status": "no_hit"}
    if examples:
        result = max(examples, key=lambda item: item[0])[1]
        result.update(stage="same" if same else "alternate", providers=sorted(candidates))
    if excluded:
        result["excluded"] = excluded
    return result


def replay(*, explore=False):
    selection, builds = load_selection()
    frozen = pinned_products(Path("discovery"))
    targets = read_json(ROOT / "targets.json")
    listings = read_json(ROOT / "listings.json")
    wanted = query_paths(targets, frozen, read_json("census/linux-64/releases.json"))
    pins = {sha: builds[sha] for sha in listings}
    rows = projections(pins, listings, wanted)
    inputs = {f: digest((ROOT / f).read_bytes()) for f in ("targets.json", "listings.json")}
    if explore:
        if inputs != read_json(ROOT / "coverage.json")["inputs"]:
            raise ValueError("Survey inputs differ from the frozen report")
        outside = {uid: scan for uid, scan in frozen["scans"].items() if uid not in targets}
        report = declarations(pins, rows, {**frozen, "scans": outside})
        report["evidence"] = "unreviewed_paths_outside_survey"
        report["survey_listings"] = len(pins)
        report["outside_listings"] = len(builds) - len(pins)
        report["packages"] = {sha: pins[sha]["name"] for sha in report["candidate_owners"]}
        return report
    index = ProviderIndex(pins, rows)
    modern = defaultdict(set)
    for sha, build in builds.items():
        if build["recent"] and build["url"].endswith(".conda"):
            modern[build["name"]].add(sha)
    first = {sha for sha, row in listings.items() if row["stage"] == "same"}
    results = {}
    for uid, target in targets.items():
        available = modern[same_name(target)]
        checked = available & first
        if available and not checked:
            raise ValueError("Missing first same-name listing")
        row = classify(target, index, builds, checked)
        if row["status"] in {"partial", "split", "no_hit"} or row.get("stage") == "alternate":
            if checked != available:
                raise ValueError("Incomplete same-name search")
        results[target["name"]] = {
            "uuid": uid, "version": target["version"], "source_tree": target["source_tree"],
            "same_builds_checked": len(checked), **row,
        }
    if len(results) != len(targets):
        raise ValueError("Duplicate JLL name")
    names = {name: row["providers"] for name, row in results.items() if "providers" in row}
    report = {
        "format": 1, "general_commit": frozen["general_commit"], "index_sha256": selection["index_sha256"],
        "inputs": inputs,
        "channel": "conda-forge", "subdir": "linux-64", "jlls": len(results), "candidates": len(names),
        "outcomes": {stage: Counter(row["status"] for row in results.values()
                                    if row.get("stage", "unmatched") == stage)
                     for stage in ("same", "alternate", "unmatched")},
        "packages": len({builds[sha]["name"] for sha in listings}),
        "listings": Counter(row["stage"] for row in listings.values()),
        "range_reads": sum(row["requests"] > 0 for row in listings.values()),
        "requests": sum(row["requests"] for row in listings.values()),
        "body_bytes": sum(row["body_bytes"] for row in listings.values()),
        "evidence": "declared_paths", "binary": "unchecked", "runtime": "unchecked", "approval": "unchecked",
    }
    return {"conda-forge.json": encode(names), "results.json": compact(results), "coverage.json": encode(report)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--jll", help="Show one JLL and its example evidence")
    mode.add_argument("--explore", action="store_true", help="Report unreviewed hits outside the cohort")
    mode.add_argument("--write", action="store_true", help="Regenerate derived views from frozen inputs")
    args = parser.parse_args()
    if args.explore:
        print(encode(replay(explore=True)).decode(), end="")
        return
    files = replay()
    for name, blob in files.items():
        if args.write:
            (ROOT / name).write_bytes(blob)
        elif (ROOT / name).read_bytes() != blob:
            raise ValueError(f"Survey view differs from replay: {name}")
    if args.jll:
        results = json.loads(files["results.json"])
        if args.jll not in results:
            parser.error("JLL outside this survey")
        print(encode({"jll": args.jll, "evidence": "declared_paths", "approval": "unchecked",
                      **results[args.jll]}).decode(), end="")
    else:
        print(files["coverage.json"].decode(), end="")


if __name__ == "__main__":
    main()
