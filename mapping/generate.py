import json
import posixpath
from collections import defaultdict
from pathlib import Path

from jsonschema import Draft202012Validator


def resolve(path, files):
    seen = set()
    while path in files and path not in seen:
        seen.add(path)
        entry = files[path]
        if "link_target" not in entry:
            return entry
        target = entry["link_target"]
        path = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
        if posixpath.isabs(path) or path == ".." or path.startswith("../"):
            return None
    return None


def product_paths(product):
    yield "path", product["path"]
    if product["kind"] == "library" and "soname" in product:
        yield "soname", posixpath.join(posixpath.dirname(product["path"]), product["soname"])


def compare(jll, owners, builds):
    hits = defaultdict(dict)
    names = {p["name"] for p in jll["products"]}
    if len(names) != len(jll["products"]):
        raise ValueError("Product names must be unique within a JLL")
    for product in jll["products"]:
        name = product["name"]
        for via, path in product_paths(product):
            for key in owners.get(path, []):
                files = builds[key]["files"]
                target = resolve(path, files)
                if target is None or (product["kind"] == "executable" and not target["executable"]):
                    continue
                match = {"product": name, "path": path, "via": via}
                if "link_target" in files[path]:
                    match["link_target"] = files[path]["link_target"]
                hits[key].setdefault(name, match)

    providers = []
    for key, matches in sorted(hits.items()):
        missing = sorted(names - matches.keys())
        providers.append({
            "build": builds[key]["build"], "matches": list(matches.values()),
            "coverage": "partial" if missing else "complete", "missing": missing,
        })
    if providers:
        return {"jll": jll, "providers": providers, "status": "Candidate"}
    return {
        "jll": jll, "providers": [], "status": "Unknown",
        "reason": jll.get("unresolved", "No matching product in the sampled builds"),
    }


def generate(snapshot):
    builds = {item["build"]["sha256"]: item for item in snapshot["builds"]}
    if len(builds) != len(snapshot["builds"]):
        raise ValueError("Duplicate build digest")
    owners = defaultdict(list)
    for key, item in builds.items():
        for path in item["files"]:
            owners[path].append(key)
    report = {
        "format": 1, "generator": "0.1.0", "general_commit": snapshot["general_commit"],
        "records": [compare(jll, owners, builds) for jll in snapshot["jlls"]],
    }
    schema = json.loads(Path("schema/candidates-v1.json").read_text())
    Draft202012Validator(schema).validate(report)
    return report


if __name__ == "__main__":
    inputs = json.loads(Path("sample/inputs.json").read_text())
    report = generate(inputs)
    Path("sample/candidates.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
