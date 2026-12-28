"""Compare declared product paths with a separately verified offline inventory."""

import argparse
import json
import re
from pathlib import Path

from jsonschema import Draft202012Validator

from .generate import ProductIndex, product_names, product_paths
from .metadata import valid_declaration


_SCHEMA = Path(__file__).resolve().parents[1] / "schema/discovery-v1.json"
_REPORT = Draft202012Validator(json.loads(_SCHEMA.read_text()))
_SHA = re.compile("[a-f0-9]{64}")


def validate_declarations(declarations):
    if not isinstance(declarations, dict):
        raise ValueError("Expected declarations keyed by archive digest")
    for digest, record in declarations.items():
        if not isinstance(digest, str) or not _SHA.fullmatch(digest) or not isinstance(record, dict):
            raise ValueError("Invalid declaration identity")
        if record.keys() == {"reason"} and isinstance(record["reason"], str) and record["reason"].strip():
            continue
        paths = record.get("paths")
        if (record.keys() != {"paths"} or not isinstance(paths, dict)
                or not all(valid_declaration(p, k) for p, k in paths.items())):
            raise ValueError("Invalid path declarations")


def declared_matches(jll, declarations):
    """Query validated declarations, preserving every possible owner of each path."""
    product_names(jll)
    hits = []
    for product in jll["products"]:
        for via, path in product_paths(product):
            owners = [(sha, kind) for sha, record in declarations.items()
                      if (kind := record.get("paths", {}).get(path)) in ("hardlink", "softlink")]
            for sha, kind in sorted(owners):
                hits.append({
                    "product": product["name"], "via": via, "path": path, "owner": sha,
                    "path_type": kind, "ambiguous": len(owners) > 1,
                    "link_target": None, "executable": None,
                })
    return hits


def _verified_coverage(jll, verified):
    verified = list(verified)
    for item in verified:
        if (not isinstance(item, dict) or not isinstance(item.get("files"), dict)
                or not isinstance(item.get("build"), dict)):
            raise ValueError("Expected a verified build and file inventory")
        build = item["build"]
        sha = build.get("sha256")
        if (not isinstance(sha, str) or not _SHA.fullmatch(sha)
                or not isinstance(build.get("name"), str) or not build["name"]):
            raise ValueError("Invalid verified archive identity")
        for entry in item["files"].values():
            if isinstance(entry, dict):
                if entry.keys() == {"executable"} and isinstance(entry["executable"], bool):
                    continue
                target = entry.get("link_target")
                if entry.keys() == {"link_target"} and isinstance(target, str) and target:
                    continue
            raise ValueError("Expected a verified file mode or link target")
    if not verified:
        return {"coverage": "unknown", "matches": [], "missing": [], "reason": "No verified inventory"}
    index = ProductIndex(verified)
    return index.coverage(jll, index.builds)


def discover(jll, declarations, verified=()):
    validate_declarations(declarations)
    report = {
        "format": 1, "source_tree": jll["source_tree"],
        "declared": declared_matches(jll, declarations),
        "unchecked": {sha: r["reason"] for sha, r in declarations.items() if "reason" in r},
        "verified": _verified_coverage(jll, verified),
        "binary": "unchecked", "runtime": "unchecked", "approval": "unchecked",
    }
    _REPORT.validate(report)
    return report


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate declaration key")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_tree")
    parser.add_argument("declarations", type=Path)
    parser.add_argument("--environment", nargs=2, metavar=("REPO", "ENV"),
                        help="Limit declarations to a project lock and replay its verified inventory")
    args = parser.parse_args()
    inputs = json.loads(Path("projects/inputs.json").read_text())
    jll = inputs["jlls"].get(args.source_tree)
    if not jll or jll["source_tree"] != args.source_tree:
        parser.error("Unknown source tree")
    try:
        declarations = json.loads(args.declarations.read_text(), object_pairs_hook=_unique)
        validate_declarations(declarations)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    verified = []
    if args.environment:
        repo, env = args.environment
        project = inputs["projects"].get(repo, {})
        if args.source_tree not in project.get("jlls", {}) or env not in project["environments"]:
            parser.error("Unknown project, environment or JLL for this lock")
        digests = project["environments"][env]
        declarations = {sha: declarations.get(sha, {"reason": "No declaration supplied"}) for sha in digests}
        for sha in digests:
            build = inputs["builds"][sha]
            if build["sha256"] != sha:
                parser.error("Mismatched locked archive")
            verified.append({"build": build, "files": build["files"]})
    print(json.dumps(discover(jll, declarations, verified), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
