"""Bind observations to exact product selections and runtime conditions."""

import hashlib
import json
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, ValidationError
from referencing import Registry, Resource

from .generate import product_names, product_paths
from .publish import encode

_SCHEMAS = Path(__file__).resolve().parents[1] / "schema"
_CANDIDATES = json.loads((_SCHEMAS / "candidates-v1.json").read_text())
_SCHEMA = json.loads((_SCHEMAS / "evidence-v1.json").read_text())
_REGISTRY = Registry().with_resource("candidates-v1.json", Resource.from_contents(_CANDIDATES))
_EVIDENCE = Draft202012Validator(_SCHEMA, registry=_REGISTRY)
_RECORD = Draft202012Validator({"$defs": _CANDIDATES["$defs"], "$ref": "#/$defs/record"})
CHECKS = tuple(_SCHEMA["$defs"]["finding"]["properties"]["check"]["enum"])


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def _check_products(scope):
    names = [p["name"] for p in scope["products"]]
    if names != sorted(set(names)):
        raise ValueError("Expected unique products sorted by name")
    packages, archives, owners = {}, {}, {}
    for product in scope["products"]:
        build = product["build"]
        name, sha = build["name"], build["sha256"]
        filename = f"{name}-{build['version']}-{build['build']}.conda"
        if build["url"] != f"https://conda.anaconda.org/conda-forge/linux-64/{filename}":
            raise ValueError(f"Build URL differs from its identity: {name}")
        if packages.setdefault(name, sha) != sha or archives.setdefault(sha, build) != build:
            raise ValueError(f"Conflicting build identities for {name}")
        if owners.setdefault(product["provider_path"], sha) != sha:
            raise ValueError(f"Conflicting providers for {product['provider_path']}")


def validate_scope(scope):
    _EVIDENCE.evolve(schema={"$defs": _SCHEMA["$defs"], "$ref": "#/$defs/scope"}).validate(scope)
    _check_products(scope)


def validate_runtime(runtime):
    _EVIDENCE.evolve(schema={"$defs": _SCHEMA["$defs"], "$ref": "#/$defs/runtime"}).validate(runtime)


def subject(record, providers):
    """Select one candidate archive digest per requested product."""
    try:
        _RECORD.validate(record)
    except ValidationError as error:
        raise ValueError(error.message) from error
    if record["status"] != "Candidate" or not isinstance(providers, dict) or not providers:
        raise ValueError("Select at least one product from a candidate")
    jll = record["jll"]
    names = product_names(jll)
    if not providers.keys() <= names:
        raise ValueError("Undeclared product")
    builds = {}
    for provider in record["providers"]:
        sha = provider["build"]["sha256"]
        matches = {m["product"]: m for m in provider["matches"]}
        if sha in builds or len(matches) != len(provider["matches"]):
            raise ValueError("Ambiguous build or product")
        if not matches.keys() <= names or names - matches.keys() != set(provider["missing"]):
            raise ValueError("Candidate matches disagree with declarations")
        builds[sha] = provider["build"], matches

    products = []
    for product in sorted(jll["products"], key=lambda p: p["name"]):
        name = product["name"]
        if name not in providers:
            continue
        sha = providers[name]
        if not isinstance(sha, str) or sha not in builds or name not in builds[sha][1]:
            raise ValueError(f"No candidate match for {name} in {sha}")
        build, matches = builds[sha]
        match = matches[name]
        if match["via"] != "rule" and (match["via"], match["path"]) not in product_paths(product):
            raise ValueError(f"Candidate path differs from the declaration for {name}")
        products.append({
            "name": name, "kind": product["kind"], "path": product["path"],
            "provider_path": match["path"], "build": deepcopy(build),
        })
    identity = {key: jll[key] for key in _SCHEMA["$defs"]["jll"]["required"]}
    scope = {"jll": identity, "products": products}
    validate_scope(scope)
    return scope


def load_evidence(document):
    _EVIDENCE.validate(document)
    for finding in document["findings"]:
        _check_products(finding["scope"])
        datetime.fromisoformat(finding["observed_at"])
        for source in finding["sources"]:
            url = urlsplit(source)
            if not url.hostname or url.username is not None or url.port == 0:
                raise ValueError("Expected an HTTPS source without credentials")
    return document["findings"]


def assess(scope, findings, checks, runtime=None):
    """Report results for the named checks. No result grants approval."""
    if (not isinstance(checks, (list, tuple)) or not checks or any(c not in CHECKS for c in checks)
            or len(set(checks)) != len(checks)):
        raise ValueError("Expected distinct requested checks")
    if scope is not None:
        validate_scope(scope)
    if runtime is not None:
        validate_runtime(runtime)
    missing = set(checks)
    passed, failed = [], []
    for finding in load_evidence({"format": 1, "findings": findings}):
        check, tested = finding["check"], finding["scope"]
        if check not in checks or scope is None or tested["jll"] != scope["jll"]:
            continue
        if check == "runtime" and (tested != scope or finding["runtime"] != runtime):
            continue
        if finding["result"] == "pass":
            if tested != scope:
                continue
            passed.append(digest(finding))
        elif all(p in scope["products"] for p in tested["products"]):
            failed.append(digest(finding))
        else:
            continue
        missing.discard(check)
    if scope is None:
        status = "Unknown"
    elif failed:
        status = "Incompatible"
    else:
        status = "Candidate" if missing else "Verified"
    return {"status": status, "passed": sorted(passed), "failed": sorted(failed), "missing": sorted(missing)}
