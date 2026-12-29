"""Count declared product paths across completed batches for a frozen General revision."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from . import discovery_refresh
from .campaign import DEFAULT_BATCHES
from .generate import product_names
from .priority import pinned_products
from .provider_cli import combined
from .providers import general_report
from .publish import encode
from .select_builds import load_selection


def declarations(pins, rows, scans):
    general = general_report(pins, rows, scans=scans)
    hits = general["rows"]
    no_products = sum(not scan["jll"]["products"] for scan in scans["scans"].values() if "jll" in scan)
    all_declared = all_in_one = ambiguous_products = ambiguous_jlls = 0
    for uuid, row in hits.items():
        owners = defaultdict(set)
        for match in row["declared"]:
            owners[match["product"]].add(match["owner"])
        missing = product_names(scans["scans"][uuid]["jll"]) - owners.keys()
        single = set.intersection(*owners.values()) if not missing else set()
        ambiguous = sum(len(digests) > 1 for digests in owners.values())
        all_declared += not missing
        all_in_one += bool(single)
        ambiguous_products += ambiguous
        ambiguous_jlls += bool(ambiguous)
        row.update(owners={key: sorted(value) for key, value in owners.items()},
                   missing=sorted(missing), single_build_owners=sorted(single))
    return {
        **general, "any_hit": len(hits), "all_declared": all_declared, "all_in_one_build": all_in_one,
        "partial": len(hits) - all_declared, "no_hit": general["jlls"] - no_products - len(hits),
        "no_products": no_products, "ambiguous_products": ambiguous_products,
        "ambiguous_jlls": ambiguous_jlls, "unchecked_builds": len(general["unchecked"]),
        "binary": "unchecked", "runtime": "unchecked",
    }


def report(roots):
    selection, builds = load_selection()
    try:
        pins, rows = combined(dict.fromkeys(roots), selection, builds)
    except KeyError as error:
        raise ValueError("Expected a completed current batch. Replay historical batches separately.") from error
    scans = pinned_products(discovery_refresh.ROOT)
    previous = discovery_refresh.shards(discovery_refresh.ROOT)
    files, _ = discovery_refresh.revision(selection, pins, rows, previous, scans=scans)
    result = json.loads(files["coverage.json"])
    general = declarations(pins, rows, scans)
    if any(general[key] != value for key, value in result["general"].items()):
        raise ValueError("Coverage differs from incremental replay")
    result["general"] = general
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", action="append", type=Path, help="Repeat for each completed manifest batch")
    args = parser.parse_args()
    print(encode(report(args.batch or DEFAULT_BATCHES)).decode(), end="")


if __name__ == "__main__":
    main()
