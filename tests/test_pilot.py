import io
import json
import tempfile
import unittest
from copy import deepcopy
from itertools import product
from pathlib import Path

from mapping.meter import Meter
from mapping.pilot import LIMITS, measure, report, sample
from mapping.project_locks import locked_build
from test_metadata import PAYLOAD, URL, archive


def build(i, name="demo", variant="x_0", fmt="conda", size=1024, timestamp=None):
    url = URL.replace("demo-1-x_0.conda", f"{name}-1-{variant}.{fmt}")
    pin = locked_build(url, {"sha256": f"{i:064x}", "size": size})
    return {**pin, "timestamp": timestamp, "recent": True, "locked": False}


def population(*items):
    return {b["sha256"]: b for b in items}


class Pilot(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cache = Path(directory.name)
        self.data = archive()
        self.demo = build(1, size=len(self.data))
        self.pin = self.demo["sha256"]
        self.builds = population(self.demo, build(2, "bad"), build(3, "old", fmt="tar.bz2"))
        self.requests = []

    def serve(self, request, timeout):
        self.requests.append(request.full_url)
        self.assertFalse(request.full_url.endswith(".tar.bz2"))
        if request.full_url != URL:
            raise OSError("private diagnostic")
        start, end = map(int, request.get_header("Range")[6:].split("-"))
        payload = self.data.index(PAYLOAD)
        self.assertTrue(end < payload or start >= payload + len(PAYLOAD))
        response = io.BytesIO(self.data[start:end + 1])
        response.status = 206
        response.headers = {"Content-Range": f"bytes {start}-{end}/{len(self.data)}"}
        return response

    def run_pass(self, **limits):
        meter = Meter(**{**LIMITS, **limits}, opener=self.serve)
        return measure(self.builds, self.cache, meter)

    def test_sample_covers_every_populated_stratum_independent_of_input_order(self):
        pins = []
        for fmt, date, size, count in product(("conda", "tar.bz2"), (None, 1, 2), (1024, 1024**2), (1, 3)):
            for _ in range(2):
                name = f"demo{len(pins)}"
                for variant in range(count):
                    pins.append(build(len(pins), name, str(variant), fmt, size, date))
        selected = sample(population(*pins))
        self.assertEqual(list(selected.items()), list(sample(population(*reversed(pins))).items()))
        self.assertEqual(len(selected), 32)
        self.assertEqual(len(set(list(selected.values())[:24])), 24)
        self.assertIn("tar.bz2/unknown/large/multiple", selected.values())
        self.assertIn("conda/older/small/single", selected.values())

    def test_dual_encoding_of_one_build_is_one_variant(self):
        selected = sample(population(build(1), build(2, fmt="tar.bz2")))
        self.assertEqual(set(selected.values()), {"conda/unknown/small/single", "tar.bz2/unknown/small/single"})

    def test_cold_and_warm_use_real_metadata_reader_and_replay_offline(self):
        cold, warm = self.run_pass(), self.run_pass()
        self.assertNotIn("private diagnostic", json.dumps(cold))
        self.assertEqual(cold["rows"][self.pin]["paths"], 2)
        self.assertEqual(len(self.requests), cold["cost"]["requests"] + warm["cost"]["requests"])
        self.assertEqual(cold["cost"]["storage_bytes"], sum(p.stat().st_size for p in self.cache.rglob("*.json")))
        self.assertGreater(cold["cost"]["storage_bytes"], 0)
        result = report(self.builds, cold, warm)
        self.assertEqual((result["population"], result["legacy"]), (3, 1))
        for which in ("cold", "warm"):
            observed = result[which]["observed"]
            self.assertEqual((observed["checked"], observed["failed"], observed["unsupported"]), (1, 1, 1))
            self.assertEqual(observed["queued"], 0)
            self.assertEqual(result[which]["projection"]["represented"], 2)
        self.assertEqual(result["warm"]["observed"]["hits"], 1)
        self.assertEqual(warm["cost"], {"requests": 1, "body_bytes": 0, "storage_bytes": 0})
        self.assertEqual(report(self.builds, *json.loads(json.dumps([cold, warm], sort_keys=True))), result)

    def test_partial_read_is_charged_and_queued_without_extrapolating(self):
        cold = self.run_pass(requests=1)
        self.assertEqual(self.requests, [URL])
        self.assertEqual(cold["cost"], {"requests": 1, "body_bytes": 22, "storage_bytes": 0})
        self.assertEqual(cold["stopped"], {"limit": "requests", "digest": self.pin, **cold["cost"]})
        self.assertEqual(cold["rows"], {})
        result = report(self.builds, cold, self.run_pass())
        self.assertEqual(result["cold"]["observed"]["queued"], 3)
        self.assertEqual(result["cold"]["projection"]["unrepresented"], 2)
        self.assertIsNone(result["cold"]["projection"]["requests"])
        self.assertEqual(result["warm"]["observed"]["checked"], 1)

    def test_limits_apply_before_io_and_during_replay(self):
        for key, maximum in LIMITS.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.run_pass(**{key: maximum + 1})
        cold = self.run_pass(body_bytes=22)
        self.assertEqual(cold["stopped"]["limit"], "body_bytes")
        self.assertEqual(self.requests, [])
        warm = self.run_pass()
        warm["limits"]["requests"] = 0
        with self.assertRaises(ValueError):
            report(self.builds, cold, warm)

    def test_empty_listing_remains_a_hit(self):
        self.data = archive(paths=[])
        self.builds = population(build(1, size=len(self.data)))
        cold, warm = self.run_pass(), self.run_pass()
        self.assertEqual(cold["rows"][self.pin]["paths"], 0)
        self.assertEqual(report(self.builds, cold, warm)["warm"]["observed"]["hits"], 1)

    def test_stratum_weights_and_observed_extremes_include_failures(self):
        self.builds = population(self.demo, *(build(i, f"bad{i}", size=1024 if i <= 48 else 1024**2)
                                              for i in range(2, 65)))
        cold = self.run_pass()
        summary = report(self.builds, cold, self.run_pass())["cold"]
        self.assertEqual(summary["observed"]["failed"], 31)
        self.assertEqual(summary["projection"]["requests"], {"estimate": 70, "low": 66, "high": 130})
        self.assertEqual(summary["projection"]["body_bytes"]["estimate"], cold["cost"]["body_bytes"] * 3)

    def test_replay_rejects_inconsistent_sample_transfer_and_cache_state(self):
        cold, warm = self.run_pass(), self.run_pass()
        for field, value in (("paths", 7), ("hit", False), ("requests", True), ("status", "unsupported")):
            altered = deepcopy(warm)
            altered["rows"][self.pin][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                report(self.builds, cold, altered)
        for key, value in (("requests", 0), ("body_bytes", -1), ("storage_bytes", LIMITS["storage_bytes"] + 1)):
            altered = deepcopy(cold)
            altered["cost"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                report(self.builds, altered, warm)
        del cold["rows"][self.pin]
        with self.assertRaises(ValueError):
            report(self.builds, cold, warm)
