"""Select recent Conda variants and reconcile locked archives with the same index."""

import argparse
import hashlib
import json
from pathlib import Path

from . import conda_census
from .comparison import baseline
from .publish import encode
from .refresh import read_stage, stage
from .repodata import identity
from .selection import recent, select

ROOT = Path("census")
PREFIX = "https://conda.anaconda.org/conda-forge/linux-64/"


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def compact(rows):
    lines = [json.dumps(key) + ":" + json.dumps(value, separators=(",", ":"), sort_keys=True)
             for key, value in sorted(rows.items())]
    return ("{\n" + ",\n".join(lines) + "\n}\n").encode()


def inputs(releases, archives, locks):
    versions, _ = recent(releases)
    records = {name: row for name, row in archives.items()
               if isinstance(row, list) and identity(name)[:2] in versions}
    for build in locks.values():
        if build["url"].startswith(PREFIX):
            name = build["url"].removeprefix(PREFIX)
            records[name] = archives.get(name, "absent")
    return records


def selection_files(census, records, locks):
    releases = json.loads(census["releases.json"])
    report, builds = select(releases, records, locks)
    data = compact(records)
    report = {
        "format": 1, "index_sha256": json.loads(census["source.json"])["source"]["body_sha256"],
        "census_sha256": digest(census["report.json"]), "records_sha256": digest(data),
        "locks_sha256": digest(encode(locks)), "package_requests": 0, **report,
    }
    return {"records.json": data, "report.json": encode(report)}, builds


def snapshot(metadata, releases, archives, locks):
    census = conda_census.snapshot(metadata, releases)
    records = inputs(releases, archives, locks)
    files, _ = selection_files(census, records, locks)
    return {**{"linux-64/" + name: blob for name, blob in census.items()},
            **{"selection/" + name: blob for name, blob in files.items()}}


def load_selection(root=ROOT):
    census = conda_census.replay(root / "linux-64")
    checked = read_stage(root / "selection")
    records = json.loads(checked["records.json"])
    locks = baseline()[0]["builds"]
    files, builds = selection_files(census, records, locks)
    if checked != files:
        raise ValueError("Selection differs from offline replay")
    return json.loads(files["report.json"]), builds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--collect", type=Path, metavar="DEST", help="Stage the census and selection together")
    mode.add_argument("--replay", type=Path, default=ROOT, metavar="DIR")
    parser.add_argument("--expect-sha256", help="Require this compressed index digest")
    parser.add_argument("--index", type=Path, help="Use already fetched repodata.json.zst with --expect-sha256")
    args = parser.parse_args()
    if (args.index or args.expect_sha256) and not args.collect:
        parser.error("Source options require --collect")
    if args.collect:
        archives = {}
        meta, releases = conda_census.collect(args.expect_sha256, archives=archives, index_path=args.index)
        files = snapshot(meta, releases, archives, baseline()[0]["builds"])
        stage(args.collect, files)
        report, builds = load_selection(args.collect)
    else:
        report, builds = load_selection(args.replay)
    print(json.dumps({"index_sha256": report["index_sha256"], "selected": len(builds)}))


if __name__ == "__main__":
    main()
