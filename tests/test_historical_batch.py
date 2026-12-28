import copy
import json
import unittest

from mapping.historical_batch import snapshot, products, priorities
from mapping.providers import general_report
from mapping.batches import selection_digest
from mapping.metadata_cache import READER_VERSION
from mapping.pilot import LIMITS
from mapping.selection import candidate


class HistoricalBatch(unittest.TestCase):
    def setUp(self):
        self.sha = "a" * 64
        self.pins = {self.sha: candidate("demo-1-x.conda", [self.sha, 4000, None])}
        self.scans = {"general_commit": "b" * 40, "scans": {"uuid": {"jll": {
            "name": "Example_jll", "source_tree": "d" * 40,
            "products": [{"kind": "library", "path": "lib/x.so", "name": "x"}]}}}}
        self.current = general_report({}, {}, scans=self.scans)
        self.stats = {"reader_version": READER_VERSION, "selection_sha256": selection_digest(self.pins),
                      "cost": {"requests": 3, "body_bytes": 123, "storage_bytes": 500},
                      "hits": 0, "queued": 0, "resumed": 0, "retries": 0, "stopped": None}
        self.rows = {self.sha: {"paths": {"lib/x.so": "softlink"}}}

    def files(self):
        evidence = {"providers": priorities(self.current), "counts": {"selected": 1}}
        return snapshot({"index_sha256": "e" * 64}, self.current, self.scans, evidence,
                        self.pins, self.rows, self.stats)

    def test_new_declarations_cannot_replace_current_owners(self):
        original = copy.deepcopy(self.current)
        report = json.loads(self.files()["report.json"])
        self.assertEqual(report["marginal_products"], [["uuid", "x"]])
        self.assertEqual(report["approval"], "unchecked")
        self.assertEqual(self.current, original)
        self.assertFalse(products(self.current))

    def test_reject_overbudget_or_unfinished_grant(self):
        self.stats["cost"]["requests"] = LIMITS["requests"] + 1
        with self.assertRaises(ValueError):
            self.files()
        self.stats["cost"]["requests"] = 3
        self.rows.clear()
        with self.assertRaises(ValueError):
            self.files()
