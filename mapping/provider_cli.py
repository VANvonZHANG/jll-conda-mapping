"""Query declared owners in one or more batches, or compare exact project locks."""

import argparse
import json
from pathlib import Path

from . import manifest_batch
from .project_locks import locked_build
from .providers import general_report, project_report
from .refresh import read_json
from .select_builds import load_selection


def combined(roots, selection, builds):
    chosen, rows = {}, {}
    for root in roots:
        pins, batch = manifest_batch.replay(root, selection, builds)
        if any(rows[sha] != batch[sha] for sha in rows.keys() & batch.keys()):
            raise ValueError("Conflicting declarations across batches")
        chosen.update(pins)
        rows.update(batch)
    return chosen, rows


def query(report, projects, name, builds):
    general = [dict(row, uuid=uuid) for uuid, row in report["rows"].items() if row["name"] == name]
    locked = [dict(row, project=repo, environment=env)
              for repo, envs in projects["projects"].items() for env, data in envs.items()
              for row in data["rows"] if row["name"] == name]
    owners = {hit["owner"] for row in general + locked for hit in row["declared"]}
    for row in locked:
        for match in row["verified"].get("matches", []):
            owners.update(hop["owner"] for hop in match["chain"])
    pins = read_json("projects/inputs.json")["builds"] | builds
    return {"name": name, "general": general, "locked": locked, "approval": "unchecked",
            "unchecked_batch_builds": len(report["unchecked"]),
            "owners": {sha: locked_build(pins[sha]["url"], pins[sha]) for sha in sorted(owners)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", action="append", type=Path)
    parser.add_argument("--jll")
    args = parser.parse_args()
    pins, rows = combined(args.batch or [manifest_batch.ROOT], *load_selection())
    report = general_report(pins, rows)
    projects = project_report()
    if args.jll:
        result = query(report, projects, args.jll, pins)
    else:
        result = {"general": report, "baseline": projects["baseline"], "comparison": projects["comparison"]}
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
