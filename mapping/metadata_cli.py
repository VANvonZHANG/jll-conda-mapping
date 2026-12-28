"""Read declared Conda paths for a pinned project build without fetching its payload."""

import argparse
import json
from pathlib import Path

from .metadata import Listing, inspect_build
from .metadata_cache import lookup
from .project_locks import locked_build


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sha256", help="Full build digest from projects/inputs.json")
    parser.add_argument("--cache", type=Path, metavar="DIR", help="Reuse declared paths by locked digest")
    args = parser.parse_args()
    builds = json.loads(Path("projects/inputs.json").read_text())["builds"]
    if args.sha256 not in builds:
        parser.error("Expected a full SHA-256 from the pinned project builds")
    row = builds[args.sha256]
    try:
        build = locked_build(row["url"], row)
        if build["sha256"] != args.sha256 or not build.items() <= row.items():
            parser.error("Build identity differs from the pinned record")
    except (KeyError, TypeError, ValueError) as error:
        parser.error(f"Invalid pinned build ({error})")

    try:
        result, hit = lookup(build, args.cache, inspect=inspect_build)
    except OSError as error:
        parser.error(f"Cannot access metadata cache ({error})")
    report = {
        "expected_build": build,
        "archive_verification": "unchecked",
        "cache_hit": hit,
        "requests": result.requests,
        "body_bytes": result.body_bytes,
    }
    if isinstance(result, Listing):
        report.update(status="declared", paths=result.paths)
    else:
        report.update(status="unchecked", reason=result.reason)
    print(json.dumps(report, sort_keys=True, indent=2))
    return 0 if isinstance(result, Listing) else 1


if __name__ == "__main__":
    raise SystemExit(main())
