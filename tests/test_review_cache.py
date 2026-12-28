import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from mapping.evidence import digest
from mapping.publish import encode
from mapping.review_cache import inspect, sync

NOW = datetime(2026, 1, 1, tzinfo=UTC)
POLICY = {"origin": "https://example.org/private", "keys": {"alice": "1" * 64}}
APPROVAL = {"scope": "demo", "runtime": "demo", "evidence": ["2" * 64], "reason": "Checked"}
TARGET = digest(APPROVAL)
REVOKE = {"target": TARGET, "reason": "Failed joint test"}


def bundle(sequence=1, **changes):
    payload = {
        "sequence": sequence, "origin": POLICY["origin"], "reviewer": "alice",
        "mapping_commit": "3" * 40, "issued_at": "2026-01-01T00:00:00Z",
        "expires_at": "2026-01-02T00:00:00Z", "approvals": [APPROVAL],
        "revocations": [], **changes,
    }
    return {"payload": payload, "signature": "fixture", "evidence": {"findings": []}}


def verify(document, policy):
    if document["signature"] != "fixture" or document["payload"]["origin"] != policy["origin"]:
        raise ValueError("Untrusted review")
    return document["payload"]


class ReviewCache(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.directory = self.root / digest(POLICY["origin"])
        self.enterContext(patch("mapping.review_cache.verify_bundle", side_effect=verify))

    def test_known_revocation_beats_a_fresh_or_expired_historical_approval(self):
        first = sync(self.root, bundle(), POLICY, NOW)
        self.assertTrue(inspect(self.root, first, TARGET, POLICY, NOW)["approved"])
        sync(self.root, bundle(2, revocations=[REVOKE]), POLICY, NOW + timedelta(hours=1))
        for hours in [2, 48]:
            result = inspect(self.root, first, TARGET, POLICY, NOW + timedelta(hours=hours))
            self.assertFalse(result["approved"])
            self.assertEqual(result["status"], "Revoked")
            self.assertEqual(result["stale"], hours == 48)
            self.assertEqual(result["last_sync"], "2026-01-01T01:00:00Z")
            self.assertEqual(result["approval"], APPROVAL)
            self.assertEqual(result["revocation"], REVOKE)
            self.assertEqual(result["origin"], POLICY["origin"])

    def test_replay_cannot_extend_signed_expiration(self):
        first = sync(self.root, bundle(), POLICY, NOW)
        later = NOW + timedelta(hours=23)
        self.assertEqual(first, sync(self.root, bundle(), POLICY, later))
        self.assertEqual(inspect(self.root, first, TARGET, POLICY, later)["status"], "Approved")
        for time in (NOW, NOW + timedelta(days=1)):
            result = inspect(self.root, first, TARGET, POLICY, time)
            self.assertFalse(result["approved"])
            self.assertEqual(result["status"], "Stale")

    def test_missing_private_snapshot_and_unknown_approval(self):
        key = sync(self.root, bundle(), POLICY, NOW)
        other = {**POLICY, "origin": "https://example.org/official"}
        missing = inspect(self.root, key, TARGET, other, NOW)
        self.assertEqual(missing["status"], "OfflineMiss")
        self.assertIsNone(missing["last_sync"])
        self.assertFalse((self.root / digest(other["origin"])).exists())
        self.assertEqual(inspect(self.root, key, "0" * 64, POLICY, NOW)["status"], "Unknown")
        for ids in [("../cache", TARGET), (key, "../cache")]:
            with self.assertRaises(ValueError):
                inspect(self.root, *ids, POLICY, NOW)

    def test_corrupt_or_missing_latest_bundle_cannot_reset_history(self):
        old = sync(self.root, bundle(), POLICY, NOW)
        new = bundle(2, revocations=[REVOKE])
        latest = sync(self.root, new, POLICY, NOW)
        path = self.directory / f"{latest}.json"
        for broken in (b"{", encode(bundle()), encode({**new, "signature": "invalid"})):
            path.write_bytes(broken)
            result = inspect(self.root, old, TARGET, POLICY, NOW)
            self.assertFalse(result["approved"])
            self.assertEqual(result["status"], "Corrupt")
        path.unlink()
        self.assertEqual(inspect(self.root, old, TARGET, POLICY, NOW)["status"], "OfflineMiss")
        for invalid in (bundle(), bundle(2), bundle(3), bundle(3, approvals=[], revocations=[REVOKE])):
            with self.assertRaises(ValueError):
                sync(self.root, invalid, POLICY, NOW)
        self.assertEqual(sync(self.root, new, POLICY, NOW), latest)
        self.assertEqual(inspect(self.root, old, TARGET, POLICY, NOW)["status"], "Revoked")

    def test_damaged_checkpoint_needs_trusted_recovery(self):
        key = sync(self.root, bundle(2), POLICY, NOW)
        path = self.directory / "checkpoint.json"
        path.write_bytes(b"{}")
        for _ in range(2):
            self.assertEqual(inspect(self.root, key, TARGET, POLICY, NOW)["status"], "Corrupt")
            with self.assertRaises(ValueError):
                sync(self.root, bundle(), POLICY, NOW)
            path.unlink(missing_ok=True)

    def test_interrupted_sync_never_exposes_old_approval(self):
        old = sync(self.root, bundle(), POLICY, NOW)
        updated = bundle(2, revocations=[REVOKE])
        path = self.directory / f"{digest(updated['payload'])}.json"
        path.mkdir()
        with self.assertRaises(OSError):
            sync(self.root, updated, POLICY, NOW)
        self.assertFalse(inspect(self.root, old, TARGET, POLICY, NOW)["approved"])
        path.rmdir()
        with self.assertRaises(ValueError):
            sync(self.root, bundle(), POLICY, NOW)
        sync(self.root, updated, POLICY, NOW)
        self.assertEqual(inspect(self.root, old, TARGET, POLICY, NOW)["status"], "Revoked")

    def test_untrusted_future_or_replaced_history_is_denied(self):
        old = sync(self.root, bundle(), POLICY, NOW)
        for invalid in (bundle(2, issued_at="2026-01-01T01:00:00Z"), {**bundle(2), "signature": "bad"}):
            with self.assertRaises(ValueError):
                sync(self.root, invalid, POLICY, NOW)
        self.assertTrue(inspect(self.root, old, TARGET, POLICY, NOW)["approved"])
        sync(self.root, bundle(2), POLICY, NOW)
        (self.directory / f"{old}.json").write_bytes(encode(bundle(2)))
        self.assertEqual(inspect(self.root, old, TARGET, POLICY, NOW)["status"], "Corrupt")

    def test_only_one_concurrent_fork_wins(self):
        barrier = Barrier(2)

        def attempt(document):
            barrier.wait(timeout=5)
            try:
                return sync(self.root, document, POLICY, NOW)
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, [bundle(), bundle(revocations=[REVOKE])]))
        self.assertEqual(results.count(None), 1)
        winner = results[0] or results[1]
        result = inspect(self.root, winner, TARGET, POLICY, NOW)
        self.assertEqual(result["approved"], winner == results[0])
