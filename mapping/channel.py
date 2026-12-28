"""Collect additional conda-forge inventories from the pinned Wflow lock."""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .collect import fetch
from .conda import read_build

SOURCE = (
    "https://raw.githubusercontent.com/Deltares/Wflow.jl/"
    "556d70a190715cfc7acd91ea2fba04fdc57617a1/pixi.lock"
)
CHANNEL = "https://conda.anaconda.org/conda-forge/linux-64/"
LIMIT = 24


def select_builds(lock, excluded):
    packages = lock.split("\npackages:\n", 1)
    if not lock.startswith("version: 7\n") or len(packages) != 2:
        raise ValueError("Expected the Wflow Pixi v7 package list")
    candidates = {}
    for row in re.split(r"(?m)^- ", packages[1]):
        url, _, fields = row.partition("\n")
        prefix = "conda: " + CHANNEL
        if not url.startswith(prefix + "lib") or not url.endswith(".conda"):
            continue
        filename = url.removeprefix(prefix).removesuffix(".conda")
        sha = re.search(r"(?m)^  sha256: ([a-f0-9]{64})$", fields)
        size = re.search(r"(?m)^  size: (\d+)$", fields)
        if not sha or not size or not re.fullmatch(r"lib[\w.+-]+-[\w.+]+-[\w.]+", filename):
            raise ValueError(f"Invalid lock entry for {filename}")
        if int(size[1]) < 1_000_000 and sha[1] not in excluded:
            candidates[filename] = sha[1]
    return sorted(candidates.items())[:LIMIT]


def main():
    parser = argparse.ArgumentParser(description="Rebuild the original inventories from complete archives")
    parser.add_argument("--verify-archives", action="store_true", required=True)
    parser.parse_args()
    sample = json.loads(Path("sample/inputs.json").read_text())
    excluded = {item["build"]["sha256"] for item in sample["builds"]}
    selected = select_builds(fetch(SOURCE).decode(), excluded)
    if len(selected) != LIMIT or len({sha for _, sha in selected}) != LIMIT:
        raise ValueError("Expected 24 distinct additional builds")
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(read_build, filename, sha, fetch) for filename, sha in selected]
        builds = [job.result() for job in jobs]
    data = {"source": SOURCE, "builds": builds}
    Path("data/builds.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    print(f"Collected {len(builds)} builds with {sum(len(b['files']) for b in builds)} owned paths")


if __name__ == "__main__":
    main()
