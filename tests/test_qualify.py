import unittest
from pathlib import Path

from mapping.evidence import assess, digest
from mapping.publish import encode
from mapping.qualify import compare, replay, selections
from mapping.refresh import read_json


class Comparisons(unittest.TestCase):
    def setUp(self):
        self.reports = read_json("qualification/reports.json")
        self.scopes = {(jll["name"], item["build"]["build"], product["name"]): scope
                       for scope, jll, item, product, _ in selections()}

    def test_published_comparisons_replay_and_cite_reports(self):
        evidence = replay(self.reports)
        self.assertEqual(encode(evidence), Path("qualification/evidence.json").read_bytes())
        for finding in evidence["findings"]:
            report = self.reports["pairs"][digest(finding["scope"])]
            self.assertEqual(finding["report_sha256"], digest(report))
            self.assertIn(report["native"]["url"], finding["sources"])
            self.assertIn(report["provider"]["url"], finding["sources"])
            self.assertNotEqual(finding["check"], "runtime")
        for build, expected in (("hb78ec9c_7", "Verified"), ("h5c3369b_0", "Incompatible")):
            scope = self.scopes["Zstd_jll", build, "libzstd"]
            self.assertEqual(scope["jll"]["version"], "1.5.7+2")
            pair = self.reports["pairs"][digest(scope)]
            delta = compare(pair["native"], pair["provider"])
            missing = [] if expected == "Verified" else ["ZSTD_copyCCtx", "ZSTD_copyDCtx"]
            self.assertEqual(delta["missing_exports"], missing)
            self.assertEqual(delta["missing_functions"], missing)
            self.assertEqual(assess(scope, evidence["findings"], ["interface"])["status"], expected)

    def test_separate_libraries_and_changed_dependencies(self):
        scopes = [self.scopes["Libiconv_jll", "h0cb94f2_3", name] for name in ("libcharset", "libiconv")]
        checks = ["interface", "dependencies"]
        findings = replay(self.reports)["findings"]
        for scope in scopes:
            self.assertEqual(assess(scope, findings, checks)["status"], "Verified")
        pair = dict(scopes[0], products=[p for scope in scopes for p in scope["products"]])
        self.assertEqual(assess(pair, findings, checks)["status"], "Candidate")
        self.reports["pairs"][digest(scopes[0])]["provider"]["needed"].append("changed.so")
        updated = replay(self.reports)["findings"]
        self.assertEqual(assess(scopes[0], updated, checks)["status"], "Incompatible")
        self.assertEqual(assess(scopes[1], updated, checks)["status"], "Verified")

    def test_swapped_native_file_or_empty_callable_baseline_cannot_pass(self):
        for product, key, value in [("libiconv", "path", "lib/libcharset.so.1.0.0"),
                                    ("libzstd", "functions", [])]:
            scope = next(scope for (_, _, name), scope in self.scopes.items() if name == product)
            native = self.reports["pairs"][digest(scope)]["native"]
            original = native[key]
            native[key] = value
            with self.subTest(product=product), self.assertRaisesRegex(ValueError, "baseline"):
                replay(self.reports)
            native[key] = original

    def test_wrong_baseline_or_missing_report_stops_replay(self):
        key = next(iter(self.reports["pairs"]))
        self.reports["pairs"][key]["native"]["sha256"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "baseline"):
            replay(self.reports)
        del self.reports["pairs"][key]
        with self.assertRaisesRegex(ValueError, "selected"):
            replay(self.reports)
