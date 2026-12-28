import json
import posixpath
from collections import defaultdict
from pathlib import Path

from jsonschema import Draft202012Validator


def resolve(path, files):
    chain = []
    seen = set()
    while path in files and path not in seen:
        seen.add(path)
        chain.append(path)
        entry = files[path]
        if "link_target" not in entry:
            return chain
        target = entry["link_target"]
        path = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
        if posixpath.isabs(path) or path == ".." or path.startswith("../"):
            return None
    return None


def product_paths(product):
    yield "path", product["path"]
    if product["kind"] == "library" and "soname" in product:
        yield "soname", posixpath.join(posixpath.dirname(product["path"]), product["soname"])


def match_product(product, files, owners=None):
    for via, path in product_paths(product):
        chain = resolve(path, files)
        if not chain:
            continue
        if product["kind"] == "executable" and not files[chain[-1]]["executable"]:
            continue
        match = {"product": product["name"], "path": path, "via": via}
        if "link_target" in files[path]:
            match["link_target"] = files[path]["link_target"]
        if owners is not None:
            match["owner"] = owners[path]
            match["chain"] = []
            for step in chain:
                hop = {"path": step, "owner": owners[step]}
                if "link_target" in files[step]:
                    hop["link_target"] = files[step]["link_target"]
                match["chain"].append(hop)
        return match


def product_names(jll):
    names = {p["name"] for p in jll["products"]}
    if len(names) != len(jll["products"]):
        raise ValueError("Product names must be unique within a JLL")
    return names


class ProductIndex:
    def __init__(self, builds):
        self.builds = {}
        self.owners = defaultdict(list)
        for item in builds:
            key = item["build"]["sha256"]
            if key in self.builds:
                raise ValueError("Duplicate build digest")
            self.builds[key] = item
            for path in item["files"]:
                self.owners[path].append(key)

    def providers(self, jll, hits):
        names = product_names(jll)
        providers = []
        for digest, matches in sorted(hits.items()):
            if matches:
                missing = sorted(names - matches.keys())
                providers.append({
                    "build": self.builds[digest]["build"],
                    "matches": [matches[p["name"]] for p in jll["products"] if p["name"] in matches],
                    "coverage": "partial" if missing else "complete", "missing": missing,
                })
        return providers

    def compare(self, jll):
        hits = defaultdict(dict)
        for product in jll["products"]:
            candidates = {key for _, path in product_paths(product)
                          for key in self.owners.get(path, [])}
            for key in candidates:
                match = match_product(product, self.builds[key]["files"])
                if match:
                    hits[key][product["name"]] = match

        providers = self.providers(jll, hits)
        if providers:
            return {"jll": jll, "providers": providers, "status": "Candidate"}
        return {
            "jll": jll, "providers": [], "status": "Unknown",
            "reason": jll.get("unresolved", "No matching product in the sampled builds"),
        }

    def coverage(self, jll, digests):
        files, owners, packages = {}, {}, set()
        for digest in digests:
            if digest not in self.builds:
                raise ValueError(f"Unknown build digest: {digest}")
            item = self.builds[digest]
            name = item["build"]["name"]
            if name in packages:
                raise ValueError(f"Multiple builds of {name}")
            packages.add(name)
            for path, entry in item["files"].items():
                if path in files:
                    raise ValueError(f"File ownership overlap: {path}")
                files[path] = entry
                owners[path] = digest

        names = product_names(jll)
        if not names or "unresolved" in jll:
            return {"coverage": "unknown", "matches": [], "missing": [],
                    "reason": jll.get("unresolved", "No product declarations")}
        matches = [match for product in jll["products"]
                   if (match := match_product(product, files, owners))]
        missing = sorted(names - {m["product"] for m in matches})
        coverage = "partial" if missing else "complete"
        return {"coverage": coverage if matches else "none", "matches": matches, "missing": missing}


def generate(snapshot):
    index = ProductIndex(snapshot["builds"])
    report = {
        "format": 1, "generator": "0.1.0", "general_commit": snapshot["general_commit"],
        "records": [index.compare(jll) for jll in snapshot["jlls"]],
    }
    schema = json.loads(Path("schema/candidates-v1.json").read_text())
    Draft202012Validator(schema).validate(report)
    return report


if __name__ == "__main__":
    inputs = json.loads(Path("sample/inputs.json").read_text())
    report = generate(inputs)
    Path("sample/candidates.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
