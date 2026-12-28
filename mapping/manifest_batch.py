"""Read one bounded set of manifests or validate a completed batch offline."""

import argparse
import json
from pathlib import Path

from .batches import run_batch, selection_digest
from .discovery import validate_declarations
from .metadata_cache import READER_VERSION
from .observations import reason
from .pilot import LIMITS, sample
from .publish import encode
from .refresh import read_stage, stage
from .select_builds import compact, digest, load_selection

ROOT = Path("manifests")


def choose(builds, page):
    if page is None:
        pins = sample(builds)
    elif type(page) is int and 0 <= page * 32 < len(builds):
        pins = sorted(builds)[page * 32:(page + 1) * 32]
    else:
        raise ValueError("Page outside the selection")
    return {key: builds[key] for key in pins}


def counts(builds, rows):
    validate_declarations(rows)
    if not rows.keys() <= builds.keys():
        raise ValueError("Unexpected manifest")
    totals = dict(listings=0, empty=0, unsupported=0, failed=0, queued=len(builds) - len(rows))
    for sha, row in rows.items():
        legacy = builds[sha]["url"].endswith(".tar.bz2")
        if (legacy != (row.get("reason") == "Unsupported archive format")
                or "reason" in row and reason(row["reason"]) != row["reason"]):
            raise ValueError("Inconsistent manifest outcome")
        if "paths" in row:
            totals["listings" if row["paths"] else "empty"] += 1
        else:
            totals["unsupported" if legacy else "failed"] += 1
    return totals


def snapshot(selection, builds, page, rows):
    totals = counts(builds, rows)
    if totals["queued"]:
        raise ValueError("Batch has unfinished work")
    data = compact(rows)
    report = {"format": 1, "reader_version": READER_VERSION, "page": page,
              "selection_sha256": digest(encode(selection)), "batch_sha256": selection_digest(builds),
              "declarations_sha256": digest(data), "counts": totals}
    return {"declarations.json": data, "report.json": encode(report)}


def replay(root, selection, builds):
    files = read_stage(root)
    page = json.loads(files["report.json"])["page"]
    chosen = choose(builds, page)
    rows = json.loads(files["declarations.json"])
    if files != snapshot(selection, chosen, page, rows):
        raise ValueError("Manifest batch differs from offline replay")
    return chosen, rows


def separate_work(work, *snapshots):
    location = work.resolve()
    for root in snapshots:
        other = root.resolve()
        if location.is_relative_to(other) or other.is_relative_to(location):
            raise ValueError("Choose a separate work directory outside snapshots")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--collect", type=Path, metavar="DEST")
    mode.add_argument("--replay", type=Path, default=ROOT)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--page", type=int, help="Zero-based page of 32 sorted pins instead of the pilot")
    parser.add_argument("--requests", type=int, default=LIMITS["requests"])
    args = parser.parse_args()
    if bool(args.work) != bool(args.collect) or not args.collect and args.page is not None:
        parser.error("Collection needs --work and --collect together. Only collection accepts --page.")
    if not 0 <= args.requests <= LIMITS["requests"]:
        parser.error("Request allowance outside the pilot budget")
    if args.collect:
        separate_work(args.work, args.collect, ROOT, Path("census"), Path("discovery"), Path("history"))
    selection, builds = load_selection()
    if args.collect:
        chosen = choose(builds, args.page)
        rows, stats = run_batch(chosen, args.work, dict(LIMITS, requests=args.requests))
        print(json.dumps({**stats, "counts": counts(chosen, rows)}))
        if stats["queued"]:
            raise SystemExit("Batch interrupted. Reuse --work to resume.")
        stage(args.collect, snapshot(selection, chosen, args.page, rows))
    chosen, rows = replay(args.collect or args.replay, selection, builds)
    print(json.dumps(counts(chosen, rows)))


if __name__ == "__main__":
    main()
