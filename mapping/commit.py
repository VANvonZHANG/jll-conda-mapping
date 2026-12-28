"""Publish a verified candidate snapshot as one fast-forward update."""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from .verify import verify_stage

REQUIRED = {
    "data/general.json", "data/scans.json", "data/channel.json",
    "mappings/v1/index.json", "mappings/v1/coverage.json", "mappings/v1/conda-forge.json",
}
SHARDS = {f"mappings/v1/conda-forge/{digit:x}.json" for digit in range(16)}
MAIN = "refs/heads/main"


def publish(stage, base, remote="origin"):
    with tempfile.TemporaryDirectory() as directory:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / "index"))

        def git(*args, data=None):
            result = subprocess.run(["git", *args], env=env, input=data, stdout=subprocess.PIPE, check=True)
            return result.stdout.decode().strip()

        if git("rev-parse", "--verify", "HEAD") != base:
            raise ValueError("Checkout differs from the expected base")
        files = verify_stage(stage)
        if not REQUIRED <= files.keys() <= REQUIRED | SHARDS or not SHARDS.intersection(files):
            raise ValueError("Unexpected or incomplete publication paths")

        git("read-tree", base)
        stale = SHARDS - files.keys()
        if stale:
            git("update-index", "--force-remove", "--", *sorted(stale))
        for path, content in files.items():
            blob = git("hash-object", "-w", "--stdin", data=content)
            git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
        tree = git("write-tree")
        if tree == git("rev-parse", f"{base}^{{tree}}"):
            return None

        if git("ls-remote", "--refs", "--", remote, MAIN) != f"{base}\t{MAIN}":
            raise ValueError("Remote main changed since collection")
        commit = git("commit-tree", tree, "-p", base, "-m", "data: refresh JLL and conda-forge candidates")
        git("push", "--quiet", "--no-follow-tags", "--recurse-submodules=no", "--", remote, f"{commit}:{MAIN}")
        return commit


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", type=Path)
    parser.add_argument("base")
    parser.add_argument("--remote", default="origin")
    args = parser.parse_args()
    print(publish(args.stage, args.base, args.remote) or "No mapping changes")
