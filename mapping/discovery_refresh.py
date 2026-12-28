"""Reconcile finished discovery batches into a separate, reviewable revision."""

import argparse
import json
from collections import Counter
from pathlib import Path

from . import conda_census, delta, manifest_batch
from .provider_cli import combined
from .providers import general_report, project_report
from .publish import encode
from .refresh import read_json, read_stage, stage
from .select_builds import compact, digest, load_selection

ROOT = Path("discovery")


def product_snapshot(scans):
    products = {uuid: {key: row["jll"][key] for key in ("name", "products", "source_tree")}
                for uuid, row in scans["scans"].items() if "jll" in row}
    return compact(products)


def pinned_products(root):
    blob = (root / "products.json").read_bytes()
    report = read_json(root / "coverage.json")
    data = json.loads(blob)
    if compact(data) != blob or digest(blob) != report["products_sha256"]:
        raise ValueError("Invalid frozen product queries")
    revision = report["general"]["general_commit"]
    live = read_json("data/scans.json")
    if revision == live["general_commit"] and product_snapshot(live) != blob:
        raise ValueError("Queries differ from the recorded General revision")
    return {"general_commit": revision, "scans": {k: {"jll": v} for k, v in data.items()}}


def coverage(selection, pins, rows, files, scans):
    census = read_json("census/linux-64/report.json")
    general = general_report(pins, rows, scans=scans)
    projects = project_report()
    selected = selection["counts"]
    return {
        "products_sha256": digest(files["products.json"]),
        "selection_sha256": digest(encode(selection)), "shards_sha256": digest(files["index.json"]),
        "census": {key: census[key] for key in ("names", "name_versions", "variants", "listed_archives")},
        "selection": selected, "batch": manifest_batch.counts(pins, rows),
        "outside_batch": selected["ready_archives"] - len(pins),
        "general": {key: general[key] for key in ("general_commit", "jlls", "products", "matched_products",
                                                   "candidate_owners", "approval")},
        "projects": {"locks": len(projects["projects"]),
                     "environments": sum(len(p) for p in projects["projects"].values()),
                     "verified_inventory": projects["baseline"], "declarations": projects["comparison"]},
    }


def shards(root):
    files = read_stage(root)
    files.pop("coverage.json")
    files.pop("products.json")
    return files


def revision(selection, pins, rows, previous=None, retired=None, *, scans=None):
    fresh, _ = delta.refresh(pins, rows)
    pending = rows.copy()
    if previous:
        version, old, evidence = delta.load(previous)
        if version == delta.READER_VERSION:
            for sha in pins.keys() & old.keys():
                if (old[sha].items() <= pins[sha].items() and "paths" in rows[sha]
                        and rows[sha] == evidence.get(sha)):
                    del pending[sha]
    files, changes = delta.refresh(pins, pending, previous=previous, retired=retired)
    if files != fresh or changes["queued"]:
        raise ValueError("Incremental replay differs from the completed batches")
    checked, observed = delta.replay(files)
    if scans is None:
        scans = read_json("data/scans.json")
    files["products.json"] = product_snapshot(scans)
    result = coverage(selection, checked, observed, files, scans)
    return {**files, "coverage.json": encode(result)}, changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stage", type=Path, metavar="DEST")
    mode.add_argument("--replay", type=Path, default=ROOT)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--index", type=Path, help="Pinned compressed index to distinguish retired filenames")
    parser.add_argument("--batch", action="append", type=Path)
    args = parser.parse_args()
    if args.previous and not args.stage or args.index and not args.previous:
        parser.error("Use --previous with --stage and --index only with --previous")
    selection, builds = load_selection()
    pins, rows = combined(args.batch or [manifest_batch.ROOT], selection, builds)
    previous = shards(args.previous) if args.previous else None
    retired = {}
    if args.index:
        conda_census.collect(selection["index_sha256"], archives=retired, index_path=args.index)
        for pin in delta.load(previous)[1].values():
            retired.setdefault(pin["url"].split("/")[-1], "absent")
    scans = None if args.stage else pinned_products(args.replay)
    files, changes = revision(selection, pins, rows, previous, retired, scans=scans)
    if args.stage:
        stage(args.stage, files)
        print(json.dumps({**changes, "filenames": dict(Counter(changes["filenames"].values()))}))
    root = args.stage or args.replay
    actual = read_stage(root)
    if actual != files:
        raise ValueError("Discovery revision differs from offline replay")
    print(files["coverage.json"].decode(), end="")


if __name__ == "__main__":
    main()
