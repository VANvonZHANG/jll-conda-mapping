"""Verify or cache an externally signed review inventory."""

import argparse
import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from .evidence import digest
from .publish import encode
from .review import verify_bundle
from .review_cache import inspect, sync


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Repeated JSON key")
    return result


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique_object)


def prepare(request, evidence):
    revision = request["mapping_commit"]
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Use a full mapping commit")

    def pinned(path):
        raw = subprocess.check_output(["git", "cat-file", "blob", f"{revision}:mappings/v1/{path}"])
        value = json.loads(raw, object_pairs_hook=unique_object)
        if encode(value) != raw:
            raise ValueError("Unexpected mapping encoding")
        return value

    index = pinned("index.json")
    revoked = {r["target"] for r in request["revocations"]}
    paths = set()
    for approval in request["approvals"]:
        if digest(approval) not in revoked:
            prefix = approval["scope"]["jll"]["uuid"][0]
            if not re.fullmatch("[a-f0-9]", prefix):
                raise ValueError("Invalid shard prefix")
            paths.add(f"conda-forge/{prefix}.json")
    payload = {**request, "index_sha256": digest(index), "evidence_sha256": digest(evidence)}
    return {"payload": payload, "index": index, "shards": {p: pinned(p) for p in paths}, "evidence": evidence}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=Path, help="Independently trusted origin and reviewer keys")
    commands = parser.add_subparsers(dest="command", required=True)
    proposal = commands.add_parser("prepare")
    proposal.add_argument("request", type=Path)
    proposal.add_argument("evidence", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("--check-git", action="store_true")
    verify.add_argument("bundle", type=Path)
    update = commands.add_parser("sync")
    update.add_argument("bundle", type=Path)
    update.add_argument("cache", type=Path)
    offline = commands.add_parser("inspect")
    offline.add_argument("cache", type=Path)
    offline.add_argument("snapshot")
    offline.add_argument("approval")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            print(encode(prepare(read(args.request), read(args.evidence))).decode(), end="")
            return
        if not args.policy:
            parser.error("Supply an independent --policy")
        policy = read(args.policy)
        now = datetime.now(UTC)
        if args.command == "inspect":
            result = inspect(args.cache, args.snapshot, args.approval, policy, now)
        else:
            bundle = read(args.bundle)
            if args.command == "sync":
                snapshot = sync(args.cache, bundle, policy, now)
                payload = bundle["payload"]
            else:
                payload = verify_bundle(bundle, policy)
                snapshot = digest(payload)
                if args.check_git:
                    expected = prepare(payload, bundle["evidence"])
                    if expected != {k: v for k, v in bundle.items() if k != "signature"}:
                        raise ValueError("Bundle differs from the cited mapping commit")
            stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
            result = {
                "origin": payload["origin"], "snapshot": snapshot, "reviewer": payload["reviewer"],
                "mapping_commit": payload["mapping_commit"], "expires_at": payload["expires_at"],
                "stale": not payload["issued_at"] <= stamp < payload["expires_at"],
                "approval_ids": [digest(a) for a in payload["approvals"]],
                "revoked_ids": [r["target"] for r in payload["revocations"]],
            }
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))
    if args.command == "inspect" and not result["approved"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
