import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from mapping.allowance import read_batch
from mapping.project_locks import locked_build
from test_metadata import PAYLOAD, URL, archive


class Allowance(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = archive()
        self.sha = hashlib.sha256(self.data).hexdigest()
        self.builds = {self.sha: locked_build(URL, {"sha256": self.sha, "size": len(self.data)})}
        self.limits = dict(requests=4, body_bytes=8192, storage_bytes=4096, seconds=30)
        self.history = [dict.fromkeys(self.limits, 0)]
        self.now = 0
        self.enterContext(patch("mapping.allowance.monotonic", lambda: self.now))
        self.send = self.enterContext(patch("urllib.request.OpenerDirector.open", side_effect=self.serve))

    def serve(self, request, timeout):
        start, end = map(int, request.get_header("Range")[6:].split("-"))
        payload = self.data.index(PAYLOAD)
        self.assertTrue(end < payload or start >= payload + len(PAYLOAD))
        self.now += 1
        response = io.BytesIO(self.data[start:end + 1])
        response.status = 206
        response.headers = {"Content-Range": f"bytes {start}-{end}/{len(self.data)}"}
        return response

    def read(self, **limits):
        self.limits.update(limits)
        return read_batch(self.builds, self.work, self.limits, self.history[-1], self.history.append)

    def test_crash_retains_the_reservation_before_the_request(self):
        self.send.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.read(requests=1)
        self.assertEqual(self.history[-1], dict(requests=1, body_bytes=23, storage_bytes=0, seconds=30))
        self.assertEqual(self.read()[1]["stopped"], "seconds")
        self.assertEqual(self.read(seconds=60)[1]["stopped"], "requests")
        self.assertEqual(self.send.call_count, 1)

    def test_retries_and_partial_reads_consume_the_same_ceiling(self):
        def throttle(request, timeout):
            self.send.side_effect = self.serve
            raise HTTPError(URL, 429, "busy", {}, None)

        self.send.side_effect = throttle
        _, stats = self.read(requests=2)
        self.assertEqual((stats["stopped"], stats["retries"]), ("requests", 1))
        self.assertEqual(self.history[-1]["body_bytes"], 22)
        self.assertEqual(self.read(requests=5, body_bytes=44)[1]["stopped"], "body_bytes")
        self.assertEqual(self.send.call_count, 2)
        rows, stats = self.read(body_bytes=8192)
        self.assertIn(self.sha, rows)
        self.assertEqual(self.history[-1]["requests"], 5)
        self.assertEqual(self.history[-1]["body_bytes"], 22 + stats["cost"]["body_bytes"])
        self.assertEqual(self.history[-1]["seconds"], 4)

    def test_persistent_throttling_leaves_the_pin_queued(self):
        self.send.side_effect = HTTPError(URL, 429, "busy", {}, None)
        rows, stats = self.read()
        self.assertEqual((rows, stats["stopped"], stats["queued"]), ({}, "HTTP 429", 1))
        self.assertEqual(self.history[-1]["requests"], 3)
        self.send.side_effect = self.serve
        self.assertIn(self.sha, self.read(requests=6)[0])

    def test_storage_is_charged_once_across_resume_and_replay(self):
        rows, _ = self.read()
        size = sum(p.stat().st_size for p in self.work.rglob("*") if p.is_file())
        self.assertEqual(self.history[-1]["storage_bytes"], size)
        self.work = self.work / "resumed"
        self.history = [dict.fromkeys(self.limits, 0)]
        _, stats = self.read(storage_bytes=size - 1)
        self.assertEqual(stats["stopped"], "storage_bytes")
        self.assertGreater(self.history[-1]["storage_bytes"], 0)
        self.assertEqual(self.read(storage_bytes=size)[0], rows)
        self.assertEqual(self.read()[0], rows)
        self.assertEqual(self.history[-1]["storage_bytes"], size)
        self.assertEqual(self.send.call_count, 6)

    def test_lost_storage_reservation_counts_even_without_a_file(self):
        def crash(cost):
            self.history.append(cost)
            if cost["storage_bytes"]:
                raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            read_batch(self.builds, self.work, self.limits, self.history[-1], crash)
        reserved = self.history[-1]["storage_bytes"]
        self.assertGreater(reserved, 0)
        self.assertFalse(any(p.is_file() for p in self.work.rglob("*")))
        _, stats = self.read(requests=6, seconds=60, storage_bytes=reserved)
        self.assertEqual(stats["stopped"], "storage_bytes")
        self.assertEqual(self.history[-1]["storage_bytes"], reserved)
        self.assertFalse(any(p.is_file() for p in self.work.rglob("*")))
