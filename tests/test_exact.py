import unittest
from pathlib import Path
from unittest.mock import patch

from mapping import exact
from mapping.evidence import digest
from mapping.refresh import read_json


class ExactLibraries(unittest.TestCase):
    def test_only_the_recorded_artifact_build_and_chain_match(self):
        comparisons = exact.pairs()
        for key, pair in comparisons.items():
            scope = pair["scope"]
            product, = scope["products"]
            native = pair["report"]["native"]
            build = product["build"]
            jll = {**scope["jll"], "archive": native}
            match = {"owner": build["sha256"], "chain": pair["chain"]}

            def check(jll=jll, match=match, build=build):
                return exact.locked_comparison(jll, product, match, {match["owner"]: build}, comparisons)

            expected = "Incompatible" if build["version"] == "1.6.0" else "Verified"
            self.assertEqual(check(), {"status": expected, "pair": key})
            self.assertEqual(pair["chain"][-1]["path"], pair["report"]["provider"]["path"])
            self.assertEqual(pair["evidence_sha256"], digest(pair["findings"]))
            self.assertEqual(pair["report_sha256"], digest(pair["report"]))
            self.assertEqual(pair["approval"], "unchecked")
            for field in ("platform", "artifact_tree", "version", "source_tree"):
                self.assertEqual(check(jll=dict(jll, **{field: "other"}))["status"], "Unknown")
            self.assertEqual(check(jll=dict(jll, archive={}))["status"], "Unknown")
            self.assertEqual(check(build=dict(build, build="other"))["status"], "Unknown")
            self.assertEqual(check(build=dict(build, sha256="0" * 64))["status"], "Unknown")
            changed = [dict(pair["chain"][0], link_target="other"), *pair["chain"][1:]]
            self.assertEqual(check(match=dict(match, chain=changed))["status"], "Unknown")

    def test_changed_middle_link_invalidates_a_report_with_the_same_terminal_path(self):
        sample = read_json("sample/inputs.json")
        item, = [entry for entry in sample["builds"] if entry["build"]["name"] == "zstd"
                 and entry["build"]["version"] == "1.5.7"]
        item["files"]["lib/libzstd.so"]["link_target"] = "libzstd.so.1.5.7"

        def read(path):
            return sample if path == "sample/inputs.json" else read_json(path)

        with patch("mapping.qualify.read_json", side_effect=read), self.assertRaisesRegex(ValueError, "binding"):
            exact.pairs()

    def test_stale_provider_file_digest_cannot_reuse_evidence(self):
        reports = read_json("qualification/reports.json")
        next(iter(reports["pairs"].values()))["provider"]["file_sha256"] = "0" * 64
        with patch("mapping.exact.read_json", return_value=reports), self.assertRaisesRegex(ValueError, "evidence"):
            exact.pairs()

    def test_general_and_project_versions_cannot_inherit_sample_results(self):
        report = exact.report([Path("manifests"), Path("priority"),
                               Path("campaign/priority-1"), Path("campaign/priority-2")])
        common = [row for row in report["libraries"] if not row["comparisons"]]
        self.assertTrue(all(row["projects"] >= 2 and row["general"]["declared"] for row in common))
        harfbuzz, = [row for row in common if row["product"] == "libharfbuzz"]
        self.assertEqual((harfbuzz["projects"], len(harfbuzz["locks"])), (3, 4))
        self.assertTrue(all(lock["status"] == "Unknown" for lock in harfbuzz["locks"]))
        libraries = {row["product"]: row for row in report["libraries"] if row["comparisons"]}
        self.assertEqual(libraries.keys(), {"libcharset", "libiconv", "libzstd"})
        iconv = libraries["libiconv"]
        self.assertEqual((iconv["projects"], len(iconv["locks"])), (3, 4))
        self.assertTrue(iconv["general"]["declared"])
        self.assertEqual(iconv["general"]["same_source_and_build"], [])
        self.assertEqual(iconv["general"]["status"], "Unknown")
        self.assertTrue(any(lock["chain"] is None for lock in iconv["locks"]))
        zstd = libraries["libzstd"]
        lock, = zstd["locks"]
        self.assertEqual(lock["version"], "1.5.7+1")
        self.assertEqual(lock["status"], "Unknown")
        pairs = [report["pairs"][key] for key in zstd["comparisons"]]
        matching, = [pair for pair in pairs if pair["chain"] == lock["chain"]]
        self.assertEqual(matching["scope"]["jll"]["version"], "1.5.7+2")
        self.assertEqual(matching["assessment"]["status"], "Verified")
        incompatible, = [pair for pair in pairs if pair["checks"]["interface"] == "fail"]
        self.assertEqual(incompatible["differences"]["missing_functions"], ["ZSTD_copyCCtx", "ZSTD_copyDCtx"])
        self.assertEqual(report["approval"], "unchecked")
