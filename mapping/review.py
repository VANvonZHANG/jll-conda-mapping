"""Verify an externally authorized inventory against its pinned inputs."""

import re
from datetime import datetime, timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from jsonschema import Draft202012Validator, ValidationError
from referencing import Registry, Resource

from .assess import select_record
from .evidence import CHECKS, assess, digest, load_evidence, subject
from .publish import encode, validate
from .refresh import read_json

CONTEXT = b"jll-conda-mapping/review/v1\x00"
MAX_LIFETIME = timedelta(days=7)


def signing_bytes(payload):
    return CONTEXT + encode(payload)


def check_signature(bundle, policy):
    payload = bundle["payload"]
    if policy.keys() != {"origin", "keys"} or policy["origin"] != payload["origin"]:
        raise ValueError("Review origin differs from the trusted policy")
    key = policy["keys"].get(payload["reviewer"])
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("Unauthorized reviewer")
    public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(key))
    public.verify(bytes.fromhex(bundle["signature"]), signing_bytes(payload))
    lifetime = datetime.fromisoformat(payload["expires_at"]) - datetime.fromisoformat(payload["issued_at"])
    if not timedelta(0) < lifetime <= MAX_LIFETIME:
        raise ValueError("Invalid review lifetime")
    for decision in payload["approvals"] + payload["revocations"]:
        if not re.fullmatch(re.escape(payload["origin"]) + r"/pull/[1-9][0-9]*", decision["review"]):
            raise ValueError("Review must cite a pull request at its origin")


def check_mapping(index, shards, payload):
    approvals = payload["approvals"]
    revoked = {r["target"] for r in payload["revocations"]}
    reviewed = {f"conda-forge/{a['scope']['jll']['uuid'][0]}.json" for a in approvals}
    if shards.keys() - reviewed:
        raise ValueError("Unexpected detail shard")
    validate({"index.json": encode(index), **{name: encode(shard) for name, shard in shards.items()}})
    for path, shard in shards.items():
        if digest(shard) != index["sha256"][path] or any(
            shard[k] != index[k] for k in ("format", "generator", "general_commit")
        ):
            raise ValueError("Detail shard differs from the signed index")
    for approval in approvals:
        if digest(approval) in revoked:
            continue
        scope = approval["scope"]
        jll = scope["jll"]
        uuid = jll["uuid"]
        row = shards[f"conda-forge/{uuid[0]}.json"]["entries"][uuid]
        record = select_record(row, uuid, jll["version"])
        if (not record or row["uuid"] != uuid or row["name"] != jll["name"]
                or uuid not in index["lookup"]["jll"][jll["name"]]):
            raise ValueError("Inconsistent JLL reference")
        if record is row.get("record") and (
            row["state"] != "applicable" or row.get("version") != jll["version"]
            or row.get("source_tree") != jll["source_tree"]
        ):
            raise ValueError("Current selection differs from the reviewed release")
        if record is not row.get("record") and row.get("version") == jll["version"]:
            raise ValueError("Historical release shadows the current selection")
        products = index["lookup"]["product"]
        for product in scope["products"]:
            if any(uuid not in products.get(product[key], []) for key in ("path", "provider_path")):
                raise ValueError("Missing product lookup for the reviewed release")
        providers = {p["name"]: p["build"]["sha256"] for p in scope["products"]}
        if (providers.keys() != {p["name"] for p in record["jll"]["products"]}
                or subject(record, providers) != scope
                or any(uuid not in index["lookup"]["build"][sha] for sha in providers.values())):
            raise ValueError("Approval requires the complete pinned JLL selection")


def check_decisions(payload, findings):
    observations = {digest(f): f for f in findings}
    if any(f["observed_at"] > payload["issued_at"] for f in findings):
        raise ValueError("Evidence postdates the signed review")
    revoked = {r["target"] for r in payload["revocations"]}
    if (len(revoked) != len(payload["revocations"])
            or not revoked <= {digest(a) for a in payload["approvals"]}):
        raise ValueError("Unknown or duplicate revocation")
    seen = set()
    for approval in payload["approvals"]:
        scope, runtime = approval["scope"], approval["runtime"]
        key = digest([scope, runtime])
        if key in seen:
            raise ValueError("Cannot reissue a decision for the same scope and runtime")
        seen.add(key)
        cited = [observations[key] for key in approval["evidence"]]
        result = assess(scope, cited, CHECKS, runtime)
        if result["status"] != "Verified" or set(result["passed"]) != set(approval["evidence"]):
            raise ValueError("Missing or unrelated evidence for the approval")
        if digest(approval) not in revoked and assess(scope, findings, CHECKS, runtime)["failed"]:
            raise ValueError("Active approval conflicts with a counterexample")


def verify_bundle(bundle, policy):
    registry = Registry()
    for name in ("candidates-v1.json", "evidence-v1.json"):
        registry = registry.with_resource(name, Resource.from_contents(read_json(f"schema/{name}")))
    try:
        Draft202012Validator(read_json("schema/review-v1.json"), registry=registry).validate(bundle)
        check_signature(bundle, policy)
        payload = bundle["payload"]
        if digest(bundle["index"]) != payload["index_sha256"] or digest(bundle["evidence"]) != payload["evidence_sha256"]:
            raise ValueError("Review inputs differ from their signed digests")
        check_mapping(bundle["index"], bundle["shards"], payload)
        check_decisions(payload, load_evidence(bundle["evidence"]))
        return payload
    except InvalidSignature as error:
        raise ValueError("Invalid review signature") from error
    except (ValidationError, KeyError, AttributeError, TypeError) as error:
        raise ValueError("Invalid review or missing referenced metadata") from error
