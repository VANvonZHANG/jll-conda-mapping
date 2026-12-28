"""Measure two bounded passes or verify the recorded pilot offline."""

import argparse
import json
import tempfile
from pathlib import Path

from .meter import Meter
from .pilot import LIMITS, measure, report
from .publish import encode
from .refresh import read_stage, stage
from .select_builds import digest, load_selection


def snapshot(selection, builds, cold, warm):
    inputs = {"selection_sha256": digest(encode(selection)), "cold": cold, "warm": warm}
    return {"inputs.json": encode(inputs), "report.json": encode(report(builds, cold, warm))}


def replay(root, selection, builds):
    files = read_stage(root)
    inputs = json.loads(files["inputs.json"])
    if files != snapshot(selection, builds, inputs["cold"], inputs["warm"]):
        raise ValueError("Pilot differs from offline replay")
    return json.loads(files["report.json"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--collect", type=Path, metavar="DEST")
    mode.add_argument("--replay", type=Path, default=Path("pilot"))
    args = parser.parse_args()
    selection, builds = load_selection()
    if args.collect:
        with tempfile.TemporaryDirectory() as directory:
            cold = measure(builds, Path(directory), Meter(**LIMITS))
            warm = measure(builds, Path(directory), Meter(**LIMITS))
        stage(args.collect, snapshot(selection, builds, cold, warm))
    data = replay(args.collect or args.replay, selection, builds)
    print(json.dumps({key: data[key] for key in ("population", "legacy", "cold", "warm")}))


if __name__ == "__main__":
    main()
