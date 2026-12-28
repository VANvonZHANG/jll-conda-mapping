"""Look up declared product paths and compare them with exact project environments."""

import json
from collections import defaultdict

from . import comparison, projects
from .discovery import declared_matches, validate_declarations
from .generate import product_paths
from .project_locks import locked_build
from .refresh import read_json, read_stage


class ProviderIndex:
    """Index one selection, keeping distinct archives for every matching path."""

    def __init__(self, builds, declarations):
        validate_declarations(declarations)
        if not declarations.keys() <= builds.keys():
            raise ValueError("Declaration outside selected builds")
        self.unchecked = {}
        self._by_path = defaultdict(dict)
        for sha, build in sorted(builds.items()):
            pin = locked_build(build["url"], build)
            if pin["sha256"] != sha or not pin.items() <= build.items():
                raise ValueError("Inconsistent provider identity")
            row = declarations.get(sha)
            if row is None or "reason" in row:
                self.unchecked[sha] = "Queued" if row is None else row["reason"]
                continue
            for path, kind in row["paths"].items():
                if kind != "directory":
                    self._by_path[path][sha] = kind

    def matches(self, jll):
        scope = defaultdict(lambda: {"paths": {}})
        for product in jll["products"]:
            for _, path in product_paths(product):
                for sha, kind in self._by_path.get(path, {}).items():
                    scope[sha]["paths"][path] = kind
        return declared_matches(jll, scope)


def general_report(builds, declarations, *, scans=None):
    if scans is None:
        scans = read_json("data/scans.json")
    index = ProviderIndex(builds, declarations)
    rows, owners = {}, set()
    jlls = products = matched = 0
    for uuid, scan in sorted(scans["scans"].items()):
        if "jll" not in scan:
            continue
        jll = scan["jll"]
        jlls += 1
        products += len(jll["products"])
        hits = index.matches(jll)
        if hits:
            owners.update(m["owner"] for m in hits)
            matched += len({m["product"] for m in hits})
            rows[uuid] = {"name": jll["name"], "source_tree": jll["source_tree"], "declared": hits}
    return {
        "general_commit": scans["general_commit"], "jlls": jlls, "products": products,
        "matched_products": matched, "candidate_owners": sorted(owners),
        "rows": rows, "unchecked": index.unchecked, "approval": "unchecked",
    }


def locked_rows(builds, declarations, digests, jlls):
    """Only the verified file inventories in an exact lock can complete a chain."""
    files, owners, _ = projects.environment(builds, digests)
    index = ProviderIndex({sha: builds[sha] for sha in digests},
                          {sha: declarations[sha] for sha in digests if sha in declarations})
    rows = []
    for jll in jlls:
        rows.append({
            "name": jll["name"], "source_tree": jll["source_tree"],
            "declared": index.matches(jll), "verified": projects.check(jll, files, owners),
        })
    return {"rows": rows, "unchecked": index.unchecked}


def project_report():
    snapshot, baseline = comparison.baseline()
    files = read_stage(projects.ROOT / "comparison")
    inputs = json.loads(files["inputs.json"])
    cold = comparison._readings(inputs["cold"])
    if files != comparison.compare(snapshot, baseline, cold, comparison._readings(inputs["warm"])):
        raise ValueError("Project comparison differs from replay")
    reference = json.loads(files["report.json"])["cold"]
    results = {}
    for repo, project in baseline["projects"].items():
        results[repo] = {}
        for name, env in project["environments"].items():
            digests = snapshot["projects"][repo]["environments"][name]
            jlls = [snapshot["jlls"][row["source_tree"]] for row in env["rows"]]
            scoped = locked_rows(snapshot["builds"], cold[0], digests, jlls)
            expected = reference["projects"][repo][name]
            declared = {row["source_tree"]: row["declared"] for row in expected["rows"]}
            if sorted(scoped["unchecked"]) != expected["unchecked_builds"]:
                raise ValueError("Unchecked project builds differ")
            matches = []
            for row, verified in zip(scoped["rows"], env["rows"], strict=True):
                if any(verified[key] != value for key, value in row["verified"].items()):
                    raise ValueError("Verified chains differ from project replay")
                hits = declared.get(row["source_tree"], [])
                if row["declared"] != [{k: v for k, v in hit.items() if k != "selected_in_baseline"}
                                       for hit in hits]:
                    raise ValueError("Declared owners differ from project replay")
                if hits or row["verified"].get("matches"):
                    matches.append(row)
            results[repo][name] = {"rows": matches, "unchecked": scoped["unchecked"]}
    return {"baseline": baseline["totals"], "comparison": reference["totals"], "projects": results}
