import hashlib
import io
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from mapping.batches import run_batch
from mapping.meter import Meter
from mapping.project_locks import locked_build
from test_metadata import PAYLOAD, URL, archive


class Batches(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = archive()
        self.pin = hashlib.sha256(self.data).hexdigest()
        self.builds = {self.pin: locked_build(URL, {"sha256": self.pin, "size": len(self.data)})}
        self.requests = []
        self.sleep = Mock()
        self.failures = []
        self.status = 206

    def serve(self, request, timeout):
        self.assertEqual(request.full_url, URL)
        self.assertGreater(timeout, 0)
        start, end = map(int, request.get_header("Range")[6:].split("-"))
        payload = self.data.index(PAYLOAD)
        self.assertTrue(end < payload or start >= payload + len(PAYLOAD))
        self.requests.append((start, end))
        if self.failures:
            raise self.failures.pop(0)
        response = io.BytesIO(self.data[start:end + 1])
        response.status = self.status
        response.headers = {"Content-Range": f"bytes {start}-{end}/{len(self.data)}"}
        if self.status != 206:
            response.read = Mock(side_effect=AssertionError("Read an ignored range"))
        return response

    def batch(self, directory="batch", *, builds=None, meter=Meter, **changes):
        limits = dict(requests=12, body_bytes=16384, storage_bytes=8192, seconds=30)
        return run_batch(self.builds if builds is None else builds, self.root / directory, limits | changes,
                         meter_factory=partial(meter, opener=self.serve), sleep=self.sleep)

    def test_interruption_and_replay_converge(self):
        legacy = "0" * 64
        self.builds[legacy] = locked_build(URL.replace(".conda", ".tar.bz2"), {"sha256": legacy, "size": 500})
        rows, partial_run = self.batch(requests=1)
        self.assertEqual(rows, {legacy: {"reason": "Unsupported archive format"}})
        self.assertEqual((partial_run["stopped"], partial_run["queued"]), ("requests", 1))
        self.assertEqual(partial_run["cost"]["body_bytes"], 22)
        resumed, stats = self.batch()
        self.assertEqual((stats["resumed"], stats["queued"]), (1, 0))
        self.assertEqual(resumed[self.pin], {"paths": {"bin/demo": "hardlink", "lib/alias": "softlink"}})
        self.assertEqual(resumed, self.batch("fresh")[0])
        replay, stats = self.batch(requests=0)
        self.assertEqual(resumed, replay)
        self.assertEqual(stats["resumed"], 2)
        self.assertFalse(any(stats["cost"].values()))

    def test_crash_after_cache_write_reuses_valid_listing(self):
        class Interrupted(Meter):
            def read(self, build, cache):
                super().read(build, cache)
                raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.batch(meter=Interrupted)
        rows, stats = self.batch(requests=0)
        self.assertIn(self.pin, rows)
        self.assertEqual(stats["hits"], 1)
        self.assertEqual(stats["cost"]["requests"], 0)

    def test_transient_errors_and_backoff_stay_inside_one_budget(self):
        self.failures = [HTTPError(URL, 429, "busy", {}, None), TimeoutError("timed out")]
        rows, stats = self.batch()
        self.assertEqual(rows, self.batch("fresh")[0])
        self.assertEqual((stats["cost"]["requests"], stats["retries"]), (5, 2))
        self.failures = [HTTPError(URL, 503, "busy", {}, None) for _ in range(4)]
        rows, stats = self.batch("busy")
        self.assertEqual(rows[self.pin], {"reason": "HTTP 503"})
        self.assertEqual(stats["cost"]["requests"], 3)
        rows, stats = self.batch("deadline", seconds=0.9)
        self.assertEqual((rows, stats["stopped"]), ({}, "seconds"))
        self.assertEqual(stats["cost"]["requests"], 1)

    def test_retry_exhausts_request_grant_before_second_open(self):
        self.failures = [TimeoutError("timed out")]
        rows, stats = self.batch(requests=1)
        self.assertEqual((rows, stats["stopped"]), ({}, "requests"))
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(stats["retries"], 0)
        self.assertEqual(self.batch()[0], self.batch("fresh")[0])

    def test_empty_manifest_is_a_completed_read(self):
        self.data = archive([])
        pin = hashlib.sha256(self.data).hexdigest()
        builds = {pin: locked_build(URL, {"sha256": pin, "size": len(self.data)})}
        rows, stats = self.batch(builds=builds)
        self.assertEqual(rows, {pin: {"paths": {}}})
        self.assertEqual(stats["queued"], 0)
        self.assertEqual(self.batch(builds=builds, requests=0)[0], rows)

    def test_ignored_range_is_terminal_without_a_body(self):
        self.status = 200
        rows, stats = self.batch()
        self.assertEqual(rows[self.pin], {"reason": "Range unavailable"})
        self.assertEqual((stats["cost"]["requests"], stats["cost"]["body_bytes"]), (1, 0))
        self.assertEqual(self.batch(requests=0)[0], rows)

    def test_concurrent_batches_share_only_matching_pins(self):
        legacy = "0" * 64
        extra = locked_build(URL.replace(".conda", ".tar.bz2"), {"sha256": legacy, "size": 500})
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.batch)
            second = pool.submit(self.batch, builds={**self.builds, legacy: extra})
            left, a = first.result()
            right, b = second.result()
        self.assertEqual(left[self.pin], right[self.pin])
        self.assertNotEqual(a["selection_sha256"], b["selection_sha256"])
        self.assertEqual(a["hits"] + b["hits"], 1)
        self.assertEqual(len(self.requests), 3)
        with patch("mapping.metadata_cache.READER_VERSION", 9):
            self.assertEqual(self.batch(requests=0)[0], {})
        changed = {**self.builds[self.pin], "sha256": "1" * 64}
        self.assertEqual(self.batch(builds={"1" * 64: changed}, requests=0)[0], {})
        with self.assertRaises(ValueError):
            self.batch(builds={self.pin: changed})

    def test_storage_includes_existing_cache_and_checkpoints(self):
        _, reference = self.batch()
        size = reference["cost"]["storage_bytes"]
        for _ in range(2):
            rows, stats = self.batch("small", storage_bytes=size - 1)
            self.assertEqual((rows, stats["stopped"]), ({}, "storage_bytes"))
            self.assertLess(sum(p.stat().st_size for p in (self.root / "small").rglob("*") if p.is_file()), size)
        self.assertIn(self.pin, self.batch("small", storage_bytes=size, requests=0)[0])

    def test_corruption_is_not_silently_refetched(self):
        for name, pattern in (("checkpoint", "*.json"), ("cache", "**/listing.json")):
            self.batch(name)
            count = len(self.requests)
            path, = (self.root / name).glob(pattern)
            path.write_bytes(b"{}")
            with self.assertRaises(ValueError):
                self.batch(name)
            self.assertEqual(len(self.requests), count)
