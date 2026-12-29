"""Compare project demand and declared paths with pinned static library evidence."""

import argparse
from collections import defaultdict
from pathlib import Path

from . import coverage, qualify
from .campaign import DEFAULT_BATCHES
from .comparison import baseline
from .evidence import assess, digest
from .generate import match_product
from .publish import encode
from .refresh import read_json


def pairs():
    reports = read_json("qualification/reports.json")
    evidence = qualify.replay(reports)
    if encode(evidence) != Path("qualification/evidence.json").read_bytes():
        raise ValueError("Static evidence differs from the recorded reports")
    result = {}
    for scope, _, item, product, _ in qualify.selections():
        key = digest(scope)
        report = reports["pairs"][key]
        findings = [finding for finding in evidence["findings"] if finding["scope"] == scope]
        owners = dict.fromkeys(item["files"], item["build"]["sha256"])
        chain = match_product(product, item["files"], owners)["chain"]
        binding = {"scope": scope, "report_sha256": digest(report), "chain": chain,
                   "evidence_sha256": digest(findings)}
        result[key] = {
            **binding, "binding_sha256": digest(binding), "report": report, "findings": findings,
            "assessment": assess(scope, findings, ["product", "interface", "dependencies"]),
            "approval": "unchecked",
        }
    bindings = {key: pair["binding_sha256"] for key, pair in result.items()}
    if encode(bindings) != Path("qualification/bindings.json").read_bytes():
        raise ValueError("Static binding changed. Review the chain and evidence together.")
    return result


def locked_comparison(jll, product, match, builds, comparisons):
    if not match:
        return {"status": "Unknown", "reason": "No verified owner chain"}
    build = builds[match["owner"]]
    native = jll.get("archive", {})
    for key, pair in comparisons.items():
        scope = pair["scope"]
        selected, = scope["products"]
        source = pair["report"]["native"]
        if (scope["jll"].items() <= jll.items()
                and all(source[k] == native.get(k) for k in ("sha256", "url"))
                and all(selected[k] == product[k] for k in ("name", "kind", "path"))
                and product.get("soname", source["soname"]) == source["soname"]
                and all(build.get(k) == v for k, v in selected["build"].items() if k != "depends" or k in build)
                and pair["chain"] == match["chain"]):
            return {"status": pair["assessment"]["status"], "pair": key}
    return {"status": "Unknown", "reason": "No static report for this artifact and owner chain"}


def _demand(snapshot, verified, comparisons):
    demand = defaultdict(list)
    for repo, project in verified["projects"].items():
        for env, data in project["environments"].items():
            for row in data["rows"]:
                jll = snapshot["jlls"][row["source_tree"]]
                matches = {m["product"]: m for m in row.get("matches", [])}
                for product in jll["products"]:
                    if product["kind"] != "library":
                        continue
                    match = matches.get(product["name"])
                    demand[jll["uuid"], product["name"]].append({
                        "project": repo, "environment": env, "version": jll["version"],
                        "source_tree": jll["source_tree"], "artifact_tree": row["artifact_tree"],
                        "chain": match["chain"] if match else None,
                        **locked_comparison(jll, product, match, snapshot["builds"], comparisons),
                    })
    return demand


def report(roots):
    observed = coverage.report(roots)
    general = observed["general"]
    snapshot, verified = baseline()
    comparisons = pairs()
    prior = defaultdict(list)
    summaries = {}
    for key, pair in comparisons.items():
        scope = pair["scope"]
        product, = scope["products"]
        prior[scope["jll"]["uuid"], product["name"]].append(key)
        native, provider = pair["report"]["native"], pair["report"]["provider"]
        summaries[key] = {
            **{k: v for k, v in pair.items() if k not in ("report", "findings")},
            "native_file_sha256": native["file_sha256"],
            "provider_file_sha256": provider["file_sha256"],
            "differences": qualify.compare(native, provider),
            "checks": {f["check"]: f["result"] for f in pair["findings"]},
        }

    libraries = []
    for (uuid, product), locks in _demand(snapshot, verified, comparisons).items():
        projects = len({lock["project"] for lock in locks})
        row = general["rows"].get(uuid, {})
        declared = [hit for hit in row.get("declared", []) if hit["product"] == product]
        references = prior.get((uuid, product), [])
        if not references and (projects < 2 or not declared):
            continue
        same = []
        for key in references:
            scope = comparisons[key]["scope"]
            selected, = scope["products"]
            if (scope["jll"]["source_tree"] == row.get("source_tree")
                    and any(hit["owner"] == selected["build"]["sha256"]
                            and hit["path"] == selected["provider_path"] for hit in declared)):
                same.append(key)
        libraries.append({
            "uuid": uuid, "name": snapshot["jlls"][locks[0]["source_tree"]]["name"],
            "product": product, "projects": projects, "locks": locks, "comparisons": references,
            "general": {"source_tree": row.get("source_tree"), "declared": declared,
                        "same_source_and_build": same, "status": "Unknown",
                        "reason": "Declarations lack verified file chains" if declared else "No declared owner"},
        })
    return {
        "general_commit": general["general_commit"], "selection_sha256": observed["selection_sha256"],
        "shards_sha256": observed["shards_sha256"], "projects_sha256": verified["inputs_sha256"],
        "libraries": sorted(libraries, key=lambda r: (-r["projects"], r["uuid"], r["product"])),
        "pairs": summaries, "runtime": "unchecked", "approval": "unchecked",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", action="append", type=Path)
    args = parser.parse_args()
    print(encode(report(args.batch or DEFAULT_BATCHES)).decode(), end="")


if __name__ == "__main__":
    main()
