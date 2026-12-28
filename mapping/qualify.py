"""Explicit static qualification of libraries in a frozen candidate sample."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from jsonschema import Draft202012Validator

from .elf import inspect_pair, tool_version
from .evidence import digest, load_evidence, subject
from .generate import ProductIndex, resolve
from .publish import encode
from .refresh import read_json, stage


def selections():
    sample = read_json("sample/inputs.json")
    plan = read_json("qualification/plan.json")
    index = ProductIndex(sample["builds"])
    selected = set()
    for jll in sample["jlls"]:
        name = jll["name"]
        if name not in plan:
            continue
        record = index.compare(jll)
        for product in jll["products"]:
            if product["kind"] != "library":
                continue
            for provider in record["providers"]:
                if product["name"] in provider["missing"]:
                    continue
                sha = provider["build"]["sha256"]
                scope = subject(record, {product["name"]: sha})
                selected.add(name)
                yield scope, jll, index.builds[sha], product, plan[name]
    if selected != plan.keys():
        raise ValueError("Plan contains a release without a library candidate")


def compare(native, provider):
    return {
        "missing_exports": sorted(set(native["exports"]) - set(provider["exports"])),
        "missing_functions": sorted(set(native["functions"]) - set(provider["functions"])),
        "changed": [key for key in ("machine", "soname", "needed") if native[key] != provider[key]],
    }


def findings(report, scope, prior):
    native, provider = report["native"], report["provider"]
    build = scope["products"][0]["build"]
    if provider["url"] != build["url"] or provider["sha256"] != build["sha256"]:
        raise ValueError("Report covers a different archive")
    for side in (native, provider):
        if not set(side["functions"]) <= set(side["exports"]):
            raise ValueError("Inconsistent dynamic symbol table")
    diff = compare(native, provider)
    mismatches = [key for key in diff["changed"] if key != "needed"]
    if diff["missing_functions"]:
        mismatches.append("missing functions " + ", ".join(diff["missing_functions"]))
    different = "needed" in diff["changed"]
    checks = [
        ("product", "archive-digests-and-resolved-paths", False, "Both product paths resolve in verified archives"),
        ("interface", "elf-machine-soname-callable-exports", bool(mismatches),
         "Native comparison differs in " + ", ".join(mismatches) if mismatches else
         "Machine and SONAME match and every native callable export is present"),
        ("dependencies", "elf-needed-names", different,
         "DT_NEEDED differs from the native library" if different else "DT_NEEDED matches the native library"),
    ]
    for check, method, failed, reason in checks:
        yield {
            "scope": scope, "check": check, "result": "fail" if failed else "pass",
            "reason": reason, "observed_at": report["observed_at"], "method": method,
            "sources": [native["url"], provider["url"], prior], "report_sha256": digest(report),
        }


def replay(reports):
    Draft202012Validator(read_json("schema/qualification-v1.json")).validate(reports)
    observations = []
    jobs = list(selections())
    if {digest(scope) for scope, *_ in jobs} != reports["pairs"].keys():
        raise ValueError("Reports do not match the selected comparisons")
    for scope, _, item, product, plan in jobs:
        report = reports["pairs"][digest(scope)]
        native = report["native"]
        if (not native["functions"] or native["soname"] != product.get("soname", native["soname"])
                or digest(native) != plan["native"]["libraries"][product["name"]]
                or any(native[key] != plan["native"][key] for key in ("url", "sha256"))):
            raise ValueError("Report covers a different native baseline")
        chain = resolve(scope["products"][0]["provider_path"], item["files"])
        if not chain or chain[-1] != report["provider"]["path"]:
            raise ValueError("Report differs from the pinned ownership chain")
        observations.extend(findings(report, scope, plan["prior"]))
    evidence = {"format": 1, "findings": observations}
    load_evidence(evidence)
    return evidence


def collect():
    reports = {"format": 1, "pairs": {}}
    tool = tool_version()
    for scope, jll, item, product, _ in selections():
        pair = inspect_pair(jll, item, product)
        reports["pairs"][digest(scope)] = {
            **pair, "tool": tool, "observed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    return reports


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", type=Path, metavar="NEW_DIRECTORY",
                        help="Download pinned inputs and stage new observations")
    parser.add_argument("--verify-archives", action="store_true", help="Allow full reads for library inspection")
    args = parser.parse_args()
    if bool(args.collect) != args.verify_archives:
        parser.error("Use --collect and --verify-archives together for a new measurement")
    reports = collect() if args.collect else read_json("qualification/reports.json")
    evidence = replay(reports)
    if args.collect:
        stage(args.collect, {"reports.json": encode(reports), "evidence.json": encode(evidence)})
    elif Path("qualification/evidence.json").read_bytes() != encode(evidence):
        raise ValueError("Checked-in findings differ from replay")
    for scope, *_ in selections():
        report = reports["pairs"][digest(scope)]
        product, = scope["products"]
        build = product["build"]
        print(json.dumps({
            "product": product["name"], "version": build["version"], "build": build["build"],
            **compare(report["native"], report["provider"]),
        }, sort_keys=True))
