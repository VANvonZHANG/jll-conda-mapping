"""Explain a particular product selection using local, scoped observations."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from jsonschema import ValidationError

from .evidence import CHECKS, assess, digest, load_evidence, subject
from .publish import ROOT


def select_record(row, uuid, version):
    records = ([row["record"]] if "record" in row else []) + row.get("history", [])
    matches = [r for r in records if r["jll"]["version"] == version and r["jll"]["uuid"] == uuid]
    if len(matches) > 1:
        raise ValueError("Ambiguous JLL release")
    return matches[0] if matches else None


def local_record(root, uuid, version):
    if not re.fullmatch(r"[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}", uuid):
        raise ValueError("Supply a canonical JLL UUID")
    index = json.loads((root / "index.json").read_bytes())
    path = f"conda-forge/{uuid[0]}.json"
    if path not in index["sha256"]:
        return None
    blob = (root / path).read_bytes()
    if hashlib.sha256(blob).hexdigest() != index["sha256"][path]:
        raise ValueError("Detail shard differs from the index")
    row = json.loads(blob)["entries"].get(uuid, {})
    return select_record(row, uuid, version)


def explain(record, providers, findings, checks, runtime=None):
    scope = None
    if record and record["status"] == "Candidate":
        scope = subject(record, providers)
    result = assess(scope, findings, checks, runtime)
    references = set(result["failed"] + result["passed"])
    return {**result, "scope": scope, "checks": checks,
            "evidence": {digest(f): f for f in findings if digest(f) in references}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("uuid")
    parser.add_argument("version")
    parser.add_argument("--views", type=Path, default=ROOT)
    parser.add_argument("--provider", action="append", required=True, metavar="PRODUCT=SHA256")
    parser.add_argument("--check", choices=CHECKS, action="append", required=True)
    parser.add_argument("--evidence", type=Path, action="append", default=[])
    parser.add_argument("--runtime", type=Path)
    args = parser.parse_args()
    providers = {}
    for entry in args.provider:
        product, _, sha = entry.partition("=")
        if not product or product in providers or not re.fullmatch("[a-f0-9]{64}", sha):
            parser.error("Supply one PRODUCT=SHA256 per product")
        providers[product] = sha
    try:
        record = local_record(args.views, args.uuid, args.version)
        findings = [f for path in args.evidence for f in load_evidence(json.loads(path.read_bytes()))]
        runtime = json.loads(args.runtime.read_bytes()) if args.runtime else None
        result = explain(record, providers, findings, args.check, runtime)
    except (OSError, ValueError, ValidationError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
