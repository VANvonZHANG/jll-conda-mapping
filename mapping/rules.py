"""Apply scoped, reviewable exceptions to automatic product matches."""

import posixpath
import re
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

from .generate import match_product
from .julia import PLATFORM


def release(item):
    return item["uuid"], item["version"], item["source_tree"]


def validate_rule(rule):
    if not isinstance(rule, dict) or rule.get("action") not in ("alias", "add", "correct", "exclude"):
        raise ValueError("Expected an alias, add, correct or exclude rule")
    fields = {"id", "action", "uuid", "version", "source_tree", "sha256", "product", "reason", "source"}
    if rule["action"] != "exclude":
        fields.add("path")
    if fields != rule.keys():
        raise ValueError(f"Missing or unexpected rule fields: {sorted(fields ^ rule.keys())}")
    for key, value in rule.items():
        if not isinstance(value, str) or not value or value.strip() != value or not value.isprintable():
            raise ValueError(f"Expected nonempty printable text for rule field {key}")
    patterns = {
        "id": r"[A-Za-z0-9][A-Za-z0-9_.-]*",
        "uuid": r"[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}",
        "version": r"[0-9]+\.[0-9]+\.[0-9]+(?:\+[0-9]+)?",
        "source_tree": r"[a-f0-9]{40}",
        "sha256": r"[a-f0-9]{64}",
    }
    for key, pattern in patterns.items():
        if not re.fullmatch(pattern, rule[key]):
            raise ValueError(f"Invalid {key} in rule {rule['id']}")
    url = urlsplit(rule["source"])
    if (url.scheme != "https" or not url.hostname or url.port == 0 or url.username is not None
            or re.search(r"[\\\s]", rule["source"])):
        raise ValueError(f"Expected an HTTPS source without credentials in rule {rule['id']}")
    if "path" in rule:
        path = rule["path"]
        if re.search(r"[:\\\s]", path) or any(p in ("", ".", "..") for p in path.split("/")):
            raise ValueError(f"Invalid relative path in rule {rule['id']}")


def load_rules(path):
    with Path(path).open("rb") as stream:
        document = tomllib.load(stream)
    if document.keys() != {"rule"} or not isinstance(document["rule"], list):
        raise ValueError("Expected only an array of rule tables")
    groups, ids, targets = {}, set(), set()
    for rule in document["rule"]:
        validate_rule(rule)
        key = release(rule)
        target = key, rule["sha256"], rule["product"]
        if rule["id"] in ids or target in targets:
            raise ValueError(f"Duplicate rule id or conflicting target: {rule['id']}")
        ids.add(rule["id"])
        targets.add(target)
        groups.setdefault(key, []).append(rule)
    for group in groups.values():
        group.sort(key=lambda rule: rule["id"])
    return groups


def edit_match(rule, product, matches, files):
    action, name = rule["action"], rule["product"]
    if (name in matches) != (action in ("correct", "exclude")):
        raise ValueError(f"Rule {rule['id']} disagrees with the automatic match")
    if action == "exclude":
        del matches[name]
        return
    path = rule["path"]
    if action == "alias" and posixpath.dirname(path) != posixpath.dirname(product["path"]):
        raise ValueError(f"Alias {rule['id']} must stay in the declared directory")
    if action == "correct" and path == matches[name]["path"]:
        raise ValueError(f"Correction {rule['id']} does not change the path")
    # Check only the requested path. A SONAME fallback would mask a broken rule.
    match = match_product({"name": name, "kind": product["kind"], "path": path}, files)
    if not match:
        raise ValueError(f"Rule {rule['id']} has no usable file in the selected build")
    matches[name] = {**match, "via": "rule"}


def apply_rules(record, index, rules):
    if record["status"] not in ("Candidate", "Unknown"):
        return record
    automatic = record.get("automatic", record)
    jll = automatic["jll"]
    if "unresolved" in jll or not jll["products"] or jll["platform"] != PLATFORM:
        return automatic
    applied = [r for r in rules.get(release(jll), ()) if r["sha256"] in index.builds]
    if not applied:
        return automatic
    products = {p["name"]: p for p in jll["products"]}
    hits = {p["build"]["sha256"]: {m["product"]: m for m in p["matches"]}
            for p in automatic["providers"]}
    for rule in applied:
        digest, name = rule["sha256"], rule["product"]
        if name not in products:
            raise ValueError(f"Rule {rule['id']} names an undeclared product")
        edit_match(rule, products[name], hits.setdefault(digest, {}), index.builds[digest]["files"])

    providers = index.providers(jll, hits)
    result = {"jll": jll, "providers": providers, "automatic": automatic, "rules": applied}
    if providers:
        return {**result, "status": "Candidate"}
    return {**result, "status": "Unknown", "reason": "All automatic matches excluded by rules"}
