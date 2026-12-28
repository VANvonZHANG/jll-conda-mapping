"""Stage or replay one historical batch outside the current discovery index."""

import argparse
import json
from pathlib import Path

from . import conda_census, history, manifest_batch
from .batches import run_batch, selection_digest
from .discovery_refresh import ROOT as DISCOVERY, pinned_products
from .metadata_cache import READER_VERSION
from .pilot import LIMITS
from .providers import general_report, project_report
from .publish import encode
from .refresh import read_json, read_stage, stage
from .select_builds import compact, digest, load_selection


def products(report):
    return {(uuid, hit["product"]) for uuid, row in report["rows"].items() for hit in row["declared"]}


def priorities(current):
    covered = {(r["name"], m["product"]) for r in current["rows"].values() for m in r["declared"]}
    builds = read_json("projects/inputs.json")["builds"]
    return sorted({builds[hit["owner"]]["name"]
                   for project in project_report()["projects"].values() for env in project.values()
                   for row in env["rows"] for hit in row["declared"]
                   if (row["name"], hit["product"]) not in covered})


def snapshot(selection, current, scans, evidence, pins, rows, stats):
    totals = manifest_batch.counts(pins, rows)
    if totals["queued"]:
        raise ValueError("Unfinished historical batch")
    if (stats.keys() != {"reader_version", "selection_sha256", "cost", "stopped", "queued",
                         "resumed", "hits", "retries"}
            or stats["selection_sha256"] != selection_digest(pins) or stats["reader_version"] != READER_VERSION
            or stats["stopped"] is not None or stats["queued"] != 0
            or stats["cost"].keys() != {"requests", "body_bytes", "storage_bytes"}
            or any(type(n) is not int or not 0 <= n <= LIMITS[k] for k, n in stats["cost"].items())
            or any(type(stats[k]) is not int or not 0 <= stats[k] <= len(pins) * factor
                   for k, factor in (("resumed", 1), ("hits", 1), ("retries", 2)))
            or stats["hits"] + stats["resumed"] > len(pins)):
        raise ValueError("Invalid historical batch counters")
    if evidence["providers"] != priorities(current):
        raise ValueError("Historical priorities differ from uncovered project products")
    observed = general_report(pins, rows, scans=scans)
    added = products(observed) - products(current)
    inputs = {"evidence.json": encode(evidence), "declarations.json": compact(rows), "grant.json": encode(stats)}
    report = {
        "format": 1, "index_sha256": selection["index_sha256"], "selection_sha256": digest(encode(selection)),
        "sha256": {k: digest(v) for k, v in inputs.items()}, "current_sha256": digest(encode(current)),
        "general_commit": current["general_commit"], "products": current["products"],
        "prior_matches": len(products(current)), "marginal_products": [list(key) for key in sorted(added)],
        "historical": evidence["counts"], "batch": totals, "observations": observed, "approval": "unchecked",
    }
    return {**inputs, "report.json": encode(report)}


def replay(root, selection, releases, builds, current, scans):
    files = read_stage(root)
    evidence = json.loads(files["evidence.json"])
    pins = history.replay(releases, builds, selection["skipped"], evidence)
    rows = json.loads(files["declarations.json"])
    stats = json.loads(files["grant.json"])
    if files != snapshot(selection, current, scans, evidence, pins, rows, stats):
        raise ValueError("Historical batch differs from offline replay")
    report = json.loads(files["report.json"])
    return pins, rows, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--collect", type=Path, metavar="DEST")
    mode.add_argument("--replay", type=Path, default=Path("history"))
    parser.add_argument("--index", type=Path)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--request", nargs=2, action="append", metavar=("NAME", "VERSION"))
    parser.add_argument("--prior", type=Path, action="append", default=[])
    args = parser.parse_args()
    if bool(args.collect) != bool(args.work) or not args.collect and (args.index or args.request):
        parser.error("Use --work with --collect. Only collection supports --index and --request.")
    if args.collect:
        manifest_batch.separate_work(args.work, args.collect, manifest_batch.ROOT, DISCOVERY,
                                     Path("history"), Path("census"), *args.prior)
    selection, builds = load_selection()
    releases = read_json("census/linux-64/releases.json")
    scans = pinned_products(DISCOVERY)
    active, declarations = manifest_batch.replay(manifest_batch.ROOT, selection, builds)
    current = general_report(active, declarations, scans=scans)
    for root in args.prior:
        prior, rows, _ = replay(root, selection, releases, builds, current, scans)
        builds.update(prior)
        active.update(prior)
        declarations.update(rows)
        current = general_report(active, declarations, scans=scans)
    if args.collect:
        archives = {}
        conda_census.collect(selection["index_sha256"], archives=archives, index_path=args.index)
        evidence, pins = history.select(releases, archives, builds, selection["skipped"],
                                        requested=args.request or (), providers=priorities(current))
        if history.replay(releases, builds, selection["skipped"], evidence) != pins:
            raise ValueError("Historical draw did not replay")
        rows, stats = run_batch(pins, args.work, LIMITS)
        print(json.dumps(stats))
        if stats["queued"]:
            raise SystemExit("Historical batch interrupted. Reuse --work to resume.")
        stage(args.collect, snapshot(selection, current, scans, evidence, pins, rows, stats))
    _, _, report = replay(args.collect or args.replay, selection, releases, builds, current, scans)
    print(json.dumps({k: v for k, v in report.items() if k != "observations"}))


if __name__ == "__main__":
    main()
