import json
import os
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from contextlib import chdir
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mapping.evidence import CHECKS, digest, subject
from mapping.publish import encode, views
from mapping.refresh import read_json
from mapping.review import signing_bytes, verify_bundle
from mapping.review_cache import inspect, sync
from mapping.review_cli import prepare

NOW = datetime(2026, 1, 10, tzinfo=UTC)
ORIGIN = "https://example.org/private/mapping"
RUNTIME = {"julia_distribution": "example", "julia_build": "1.12.7+0",
           "environment": "a" * 64, "caller": "demo", "workload": "joint conversion"}


class SignedReviews(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.key = Ed25519PrivateKey.generate()
        self.policy = {"origin": ORIGIN, "keys": {"alice": self.key.public_key().public_bytes_raw().hex()}}
        sample = read_json("sample/inputs.json")
        jll = next(j for j in sample["jlls"] if j["name"] == "Libiconv_jll")
        uuid = jll["uuid"]
        entry = {key: jll[key] for key in ("name", "version", "source_tree")}
        files = views({"general_commit": "1" * 40, "packages": {uuid: entry}},
                      {"general_commit": "1" * 40, "scans": {uuid: {"jll": jll}}},
                      {"jlls": []}, sample)
        shard_path = f"conda-forge/{uuid[0]}.json"
        shard = json.loads(files[shard_path])
        self.record = shard["entries"][uuid]["record"]
        self.sha = self.record["providers"][0]["build"]["sha256"]
        scope = subject(self.record, {p["name"]: self.sha for p in jll["products"]})
        findings = [{
            "scope": scope, "check": check, "method": "synthetic test", "result": "pass",
            "observed_at": "2026-01-09T00:00:00Z", "sources": ["https://example.org/test"],
            "reason": "Synthetic joint observation", **({"runtime": RUNTIME} if check == "runtime" else {}),
        } for check in CHECKS]
        self.approval = {
            "scope": scope, "runtime": RUNTIME, "evidence": [digest(f) for f in findings],
            "review": ORIGIN + "/pull/1", "reason": "Synthetic approval",
        }
        self.target = digest(self.approval)
        self.payload = {
            "format": 1, "origin": ORIGIN, "reviewer": "alice", "sequence": 1,
            "mapping_commit": "2" * 40, "issued_at": "2026-01-10T00:00:00Z",
            "expires_at": "2026-01-15T00:00:00Z", "approvals": [self.approval], "revocations": [],
        }
        self.bundle = {
            "index": json.loads(files["index.json"]), "shards": {shard_path: shard},
            "evidence": {"format": 1, "findings": findings}, "payload": self.payload,
        }
        self.sign()

    def sign(self):
        self.payload.update(index_sha256=digest(self.bundle["index"]),
                            evidence_sha256=digest(self.bundle["evidence"]))
        self.bundle["signature"] = self.key.sign(signing_bytes(self.payload)).hex()

    def revoke(self):
        self.payload.update(sequence=2, revocations=[
            {"target": self.target, "review": ORIGIN + "/pull/2", "reason": "Joint regression"},
        ])
        self.sign()

    def test_revocation_blocks_the_old_mapping_even_after_expiry_and_repair(self):
        old = sync(self.root, self.bundle, self.policy, NOW)
        self.assertTrue(inspect(self.root, old, self.target, self.policy, NOW)["approved"])
        self.revoke()
        latest = sync(self.root, self.bundle, self.policy, NOW)
        path = self.root / digest(ORIGIN) / f"{latest}.json"
        path.write_bytes(b"{}")
        self.assertEqual(inspect(self.root, old, self.target, self.policy, NOW)["status"], "Corrupt")
        sync(self.root, self.bundle, self.policy, NOW)
        for days in (0, 8):
            result = inspect(self.root, old, self.target, self.policy, NOW + timedelta(days=days))
            self.assertEqual(result["status"], "Revoked")
            self.assertFalse(result["approved"])
            self.assertEqual(result["revocation"]["reason"], "Joint regression")
            self.assertEqual(result["origin"], ORIGIN)
            self.assertEqual(result["stale"], days > 0)
        self.payload["approvals"].append(dict(self.approval, reason="Reissue"))
        self.sign()
        with self.assertRaisesRegex(ValueError, "reissue"):
            verify_bundle(self.bundle, self.policy)

    def test_unauthorized_unsigned_and_tampered_inputs(self):
        self.assertEqual(verify_bundle(self.bundle, self.policy), self.payload)
        for policy in (dict(self.policy, keys={}), dict(self.policy, origin="https://example.org/other"),
                       dict(self.policy, keys={"alice": "1" * 64})):
            with self.assertRaises(ValueError):
                verify_bundle(self.bundle, policy)
        for key in self.bundle:
            bad = deepcopy(self.bundle)
            del bad[key]
            with self.assertRaises(ValueError):
                verify_bundle(bad, self.policy)
        for key in ("index", "evidence", "shards", "payload"):
            bad = deepcopy(self.bundle)
            if key == "shards":
                next(iter(bad["shards"].values()))["generator"] = "tampered"
            elif key == "payload":
                bad[key]["sequence"] += 1
            else:
                bad[key].clear()
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_bundle(bad, self.policy)

    def test_uncited_failure_vetoes_active_approval(self):
        findings = self.bundle["evidence"]["findings"]
        single = subject(self.record, {"libcharset": self.sha})
        findings.append(dict(findings[1], scope=single, result="fail", reason="Missing interface"))
        self.sign()
        with self.assertRaisesRegex(ValueError, "counterexample"):
            verify_bundle(self.bundle, self.policy)
        self.revoke()
        verify_bundle(self.bundle, self.policy)

    def test_missing_evidence_wrong_workload_partial_selection_and_excess_lifetime(self):
        self.payload["expires_at"] = "2026-02-10T00:00:00Z"
        self.sign()
        with self.assertRaisesRegex(ValueError, "lifetime"):
            verify_bundle(self.bundle, self.policy)
        self.payload["expires_at"] = "2026-01-15T00:00:00Z"
        self.approval["runtime"] = dict(RUNTIME, workload="different")
        self.sign()
        with self.assertRaisesRegex(ValueError, "evidence"):
            verify_bundle(self.bundle, self.policy)
        self.approval["runtime"] = RUNTIME
        self.bundle["evidence"]["findings"].pop()
        self.sign()
        with self.assertRaisesRegex(ValueError, "missing"):
            verify_bundle(self.bundle, self.policy)
        self.approval["scope"] = subject(self.record, {"libcharset": self.sha})
        self.sign()
        with self.assertRaisesRegex(ValueError, "complete"):
            verify_bundle(self.bundle, self.policy)

    def test_cannot_omit_prior_failure_even_after_cache_damage(self):
        original = deepcopy(self.bundle)
        findings = self.bundle["evidence"]["findings"]
        scope = subject(self.record, {"libiconv": self.sha})
        findings.append(dict(findings[1], scope=scope, result="fail"))
        self.payload["approvals"] = []
        self.bundle["shards"] = {}
        self.sign()
        old = sync(self.root, self.bundle, self.policy, NOW)
        (self.root / digest(ORIGIN) / f"{old}.json").unlink()
        self.bundle = original
        self.payload = original["payload"]
        self.payload["sequence"] = 2
        self.sign()
        with self.assertRaisesRegex(ValueError, "prior counterexamples"):
            sync(self.root, self.bundle, self.policy, NOW)

    def test_withdrawal_cannot_block_revocation_of_old_approval(self):
        old = sync(self.root, self.bundle, self.policy, NOW)
        self.revoke()
        self.bundle["shards"] = {}
        self.bundle["index"]["lookup"]["build"] = {}
        self.sign()
        sync(self.root, self.bundle, self.policy, NOW)
        result = inspect(self.root, old, self.target, self.policy, NOW)
        self.assertEqual(result["status"], "Revoked")
        self.assertFalse(result["approved"])

    def test_resigned_but_inconsistent_candidate_metadata(self):
        path, shard = next(iter(self.bundle["shards"].items()))
        row = next(iter(shard["entries"].values()))
        for field, value in [("state", "pending"), ("source_tree", "0" * 40), ("version", "9.0.0")]:
            original = row[field]
            row[field] = value
            self.bundle["index"]["sha256"][path] = digest(shard)
            self.sign()
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "Current selection"):
                verify_bundle(self.bundle, self.policy)
            row[field] = original
        self.bundle["index"]["sha256"][path] = digest(shard)
        self.bundle["index"]["lookup"]["product"].clear()
        self.sign()
        with self.assertRaisesRegex(ValueError, "product lookup"):
            verify_bundle(self.bundle, self.policy)

    def test_prepare_reads_objects_at_the_pinned_commit(self):
        root = self.root / "checkout"
        root.mkdir()
        env = {"PATH": os.environ["PATH"], "HOME": str(self.root), "GIT_CONFIG_NOSYSTEM": "1"}

        def git(*args):
            return subprocess.check_output(["git", *args], env=env, text=True).strip()

        with chdir(root):
            git("init", "-q", "-b", "main")
            for name, obj in {"index.json": self.bundle["index"], **self.bundle["shards"]}.items():
                path = Path("mappings/v1") / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(encode(obj))
            git("add", "mappings")
            git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "Sample")
            self.payload["mapping_commit"] = git("rev-parse", "HEAD")
            Path("mappings/v1/index.json").write_text("{}")
            prepared = prepare(self.payload, self.bundle["evidence"])
            self.assertNotIn("signature", prepared)
            self.assertEqual(prepared["index"], self.bundle["index"])
            self.assertEqual(prepared["shards"], self.bundle["shards"])

    def test_cli_sync_and_historical_read(self):
        now = datetime.now(UTC)
        self.payload["issued_at"] = (now - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.payload["expires_at"] = (now + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.sign()
        policy, bundle = self.root / "policy", self.root / "bundle"
        policy.write_bytes(encode(self.policy))
        bundle.write_bytes(encode(self.bundle))
        cmd = [sys.executable, "-m", "mapping.review_cli", "--policy", policy]
        update = cmd + ["sync", bundle, self.root]
        summary = json.loads(subprocess.check_output(update))
        read = cmd + ["inspect", self.root, summary["snapshot"], self.target]
        self.assertTrue(json.loads(subprocess.check_output(read))["approved"])
        self.revoke()
        bundle.write_bytes(encode(self.bundle))
        subprocess.check_output(update)
        denied = subprocess.run(read, capture_output=True)
        self.assertEqual(denied.returncode, 1)
        self.assertEqual(json.loads(denied.stdout)["status"], "Revoked")
