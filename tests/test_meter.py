import hashlib
import io
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from http.client import HTTPResponse, IncompleteRead
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.response import addinfourl

from mapping.metadata import Listing, Unchecked
from mapping.meter import BudgetStop, Meter
from test_metadata import PAYLOAD, URL, archive


class RangeBudgets(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cache = Path(directory.name)
        self.data = archive()
        self.build = {"url": URL, "size": len(self.data), "sha256": hashlib.sha256(self.data).hexdigest()}
        self.transfers = []
        self.grants = []

    def serve(self, request, timeout):
        start, end = map(int, request.get_header("Range")[6:].split("-"))
        payload = self.data.index(PAYLOAD)
        self.assertTrue(end < payload or start >= payload + len(PAYLOAD))
        self.assertEqual(request.full_url, URL)
        self.assertGreater(timeout, 0)
        body = self.data[start:end + 1]
        self.transfers.append(len(body))
        response = io.BytesIO(body)
        response.status = 206
        response.headers = {"Content-Range": f"bytes {start}-{end}/{len(self.data)}"}
        return response

    def meter(self, **changes):
        defaults = dict(requests=10, body_bytes=8192, storage_bytes=4096, seconds=90,
                        opener=self.serve, reserve=self.grants.append)
        return Meter(**(defaults | changes))

    def test_no_request_without_room_for_overread(self):
        for key, value in (("body_bytes", 22), ("requests", 0), ("seconds", 0)):
            with self.subTest(key=key), self.assertRaisesRegex(BudgetStop, key):
                self.meter(**{key: value}).read(self.build, self.cache)
        self.assertEqual(self.transfers, [])
        self.assertEqual(self.grants, [])

    def test_stop_between_ranges_keeps_only_spent_cost(self):
        meter = self.meter(body_bytes=23)
        with self.assertRaisesRegex(BudgetStop, "body_bytes"):
            meter.read(self.build, self.cache)
        self.assertEqual(self.transfers, [22])
        self.assertEqual(self.grants, [dict(requests=1, body_bytes=23, storage_bytes=0)])
        self.assertEqual(meter.cost(), dict(requests=1, body_bytes=22, storage_bytes=0))
        self.assertEqual(list(self.cache.rglob("*.json")), [])

    def test_storage_grant_uses_exact_record_size_and_hits_are_free(self):
        meter = self.meter()
        cold = meter.read(self.build, self.cache)
        path, = self.cache.rglob("*.json")
        size = path.stat().st_size
        self.assertEqual(cold.result.paths["bin/demo"], "hardlink")
        self.assertFalse(cold.hit)
        self.assertEqual(meter.cost(), dict(requests=len(self.transfers), body_bytes=sum(self.transfers),
                                            storage_bytes=size))
        self.assertEqual(self.grants[-1], meter.cost())
        free = self.meter(requests=0, body_bytes=0, storage_bytes=0)
        self.assertEqual(free.read(self.build, self.cache), (Listing(cold.result.paths, 0, 0), True))
        self.assertEqual(free.cost(), dict(requests=0, body_bytes=0, storage_bytes=0))
        short = self.meter(storage_bytes=size - 1)
        with self.assertRaisesRegex(BudgetStop, "storage_bytes"):
            short.read(self.build, self.cache / "short")
        self.assertEqual(short.cost()["storage_bytes"], 0)
        self.assertEqual(list(self.cache.rglob("*.json")), [path])

    def test_interrupted_reservation_never_opens_the_request(self):
        for error in (KeyboardInterrupt(), OSError("checkpoint write failed")):
            meter = self.meter(reserve=Mock(side_effect=error))
            with self.assertRaises((KeyboardInterrupt, RuntimeError)):
                meter.read(self.build, self.cache)
            self.assertEqual(meter.cost()["requests"], 0)
            self.assertEqual(self.transfers, [])

    def test_http_failures_count_once_and_leave_retries_to_caller(self):
        opener = Mock(side_effect=[HTTPError(URL, 429, "busy", {}, None), TimeoutError("timed out")])
        meter = self.meter(opener=opener, requests=2)
        for reason in ("HTTP 429", "timed out"):
            self.assertEqual(meter.read(self.build, self.cache), (Unchecked(reason, 1, 0), False))
        with self.assertRaisesRegex(BudgetStop, "requests"):
            meter.read(self.build, self.cache)
        self.assertEqual(opener.call_count, 2)

    def test_default_transport_does_not_follow_redirects(self):
        headers = Message()
        headers["Location"] = "https://example.invalid/other"
        response = addinfourl(io.BytesIO(), headers, URL, 302)
        response.msg = "Found"
        response.read = Mock(side_effect=AssertionError("read redirect body"))
        with patch("urllib.request.HTTPSHandler.https_open", side_effect=[response]) as send:
            result = self.meter(opener=None).read(self.build)
        self.assertEqual(result, (Unchecked("HTTP 302", 1, 0), False))
        self.assertEqual(send.call_count, 1)

    def test_oversized_info_stops_at_directory_without_requesting_the_member(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as package:
            package.writestr("metadata.json", b"{}")
            package.writestr("pkg-demo-1-x_0.tar.zst", PAYLOAD)
            package.writestr("info-demo-1-x_0.tar.zst", b"x" * (8 * 1024**2 + 1))
        self.data = data.getvalue()
        build = dict(self.build, size=len(self.data), sha256=hashlib.sha256(self.data).hexdigest())
        result = self.meter(body_bytes=len(self.data)).read(build, self.cache)
        self.assertIsInstance(result.result, Unchecked)
        self.assertEqual(result.result.requests, 2)
        self.assertLess(sum(self.transfers), 1024)
        self.assertEqual(list(self.cache.rglob("*.json")), [])

    def test_ignored_range_and_partial_body_never_cache(self):
        for status, body, size in ((200, AssertionError("payload read"), 0),
                                   (206, IncompleteRead(b"xyz"), 3), (206, b"x" * 23, 23)):
            with self.subTest(status=status, size=size):
                def serve(request, timeout):
                    response = self.serve(request, timeout)
                    response.status = status
                    response.read = Mock(side_effect=[body])
                    return response

                meter = self.meter(opener=serve)
                reading = meter.read(self.build, self.cache)
                self.assertIsInstance(reading.result, Unchecked)
                self.assertEqual(reading.result.body_bytes, size)
                self.assertEqual(meter.cost(), dict(requests=1, body_bytes=size, storage_bytes=0))
        self.assertEqual(list(self.cache.rglob("*.json")), [])

    def test_deadline_applies_to_grant_open_and_body(self):
        now = 0

        def reserve(cost):
            nonlocal now
            now += 0.25

        def serve(request, timeout):
            nonlocal now
            self.assertEqual(timeout, 0.75)
            now += 0.75
            response = self.serve(request, timeout)
            response.read = Mock(side_effect=AssertionError("read after deadline"))
            return response

        meter = self.meter(clock=lambda: now, seconds=1, opener=serve, reserve=reserve)
        with self.assertRaisesRegex(BudgetStop, "seconds"):
            meter.read(self.build, self.cache)
        self.assertEqual(meter.cost(), dict(requests=1, body_bytes=0, storage_bytes=0))

    def test_real_http_stream_counts_chunks_before_timeout(self):
        def serve(request, timeout):
            response = self.serve(request, timeout)
            socket = Mock()
            fields = response.headers["Content-Range"]
            wire = f"HTTP/1.1 206 Partial Content\r\nContent-Range: {fields}\r\nContent-Length: 22\r\n\r\n"
            source = io.BytesIO(wire.encode())
            source.read1 = Mock(side_effect=[b"xy", TimeoutError("timed out")])
            socket.makefile.return_value = source
            stream = HTTPResponse(socket)
            stream.begin()
            return stream

        meter = self.meter(opener=serve)
        self.assertEqual(meter.read(self.build), (Unchecked("timed out", 1, 2), False))
        self.assertEqual(meter.cost()["body_bytes"], 2)

    def test_waiting_for_another_cache_writer_consumes_the_deadline(self):
        now = 0

        def wait(seconds):
            nonlocal now
            now += seconds

        meter = self.meter(clock=lambda: now, seconds=0.01)
        with (
            patch("fcntl.flock", side_effect=BlockingIOError),
            patch("time.sleep", wait),
            self.assertRaisesRegex(BudgetStop, "seconds"),
        ):
            meter.read(self.build, self.cache)
        self.assertEqual(now, 0.01)
        self.assertEqual(self.transfers, [])

    def test_concurrent_meters_share_only_validated_cache_entries(self):
        meters = [self.meter() for _ in range(3)]
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda meter: meter.read(self.build, self.cache), meters))
        self.assertEqual(sum(row.hit for row in results), 2)
        self.assertEqual(len(self.transfers), 3)
        self.assertTrue(all(row.result.paths == results[0].result.paths for row in results))
