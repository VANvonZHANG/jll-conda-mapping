import json
from collections import defaultdict
from dataclasses import dataclass
from itertools import zip_longest

from .providers import general_report, project_report
from .publish import encode
from .refresh import read_json
from .select_builds import compact, digest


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


def products(report):
    return {(uuid, hit["product"]) for uuid, row in report["rows"].items() for hit in row["declared"]}


def priorities(current):
    covered = {(r["name"], m["product"]) for r in current["rows"].values() for m in r["declared"]}
    builds = read_json("projects/inputs.json")["builds"]
    return sorted({builds[hit["owner"]]["name"]
                   for project in project_report()["projects"].values() for env in project.values()
                   for row in env["rows"] for hit in row["declared"]
                   if (row["name"], hit["product"]) not in covered})


def priority_order(builds, pilot, hints):
    names = set(hints)
    groups = defaultdict(list)
    for sha, build in builds.items():
        if (build["name"] in names and sha not in pilot and build["recent"] and not build["locked"]
                and build["url"].endswith(".conda")):
            timestamp = build["timestamp"]
            groups[build["name"]].append((timestamp is None, -(timestamp or 0), sha))
    rounds = zip_longest(*(sorted(groups[name]) for name in sorted(groups)))
    return [item[2] for row in rounds for item in row if item is not None]


@dataclass(frozen=True)
class PriorityPage:
    number: int
    pins: list
    scans: dict
    prior: set
    evidence: dict

    @classmethod
    def draw(cls, number, builds, pilot, rows, pilot_sha256, scans):
        current = general_report(pilot, rows, scans=scans)
        hints = priorities(current)
        order = priority_order(builds, pilot, hints)
        if type(number) is not int or not 0 <= number * 32 < len(order):
            raise ValueError("Page outside the priority selection")
        evidence = {
            "policy": 1, "pilot_sha256": pilot_sha256, "products_sha256": digest(product_snapshot(scans)),
            "hints_sha256": digest(encode(hints)), "provider_hints": len(hints),
            "eligible_providers": len({builds[sha]["name"] for sha in order}), "eligible_builds": len(order),
            "general_commit": current["general_commit"], "products": current["products"],
        }
        return cls(number, order[number * 32:(number + 1) * 32], scans, products(current), evidence)

    def report(self, builds, rows):
        observed = general_report(builds, rows, scans=self.scans)
        added = products(observed) - self.prior
        return {**self.evidence, "prior_matches": len(self.prior), "approval": "unchecked",
                "marginal_products": [list(key) for key in sorted(added)]}
