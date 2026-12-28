import json
import unittest
from copy import deepcopy
from pathlib import Path

from jsonschema import ValidationError

from mapping.evidence import CHECKS, assess, digest, load_evidence, subject, validate_scope

RUNTIME = {
    "julia_distribution": "official", "julia_build": "1.12.7",
    "environment": "c" * 64, "caller": "example@1", "workload": "round-trip",
}


def observation(scope, check="interface", result="pass", **extra):
    return {
        "scope": scope, "check": check, "result": result,
        "method": "fixture", "observed_at": "2026-01-02T03:04:05Z",
        "sources": ["https://example.org/reports/1"], "reason": "fixture result",
        **extra,
    }


class Evidence(unittest.TestCase):
    def setUp(self):
        sample = json.loads(Path("sample/candidates.json").read_text())
        records = {r["jll"]["name"]: r for r in sample["records"]}
        self.zstd = records["Zstd_jll"]
        self.first, self.second = [p["build"]["sha256"] for p in self.zstd["providers"]]
        self.library = subject(self.zstd, {"libzstd": self.first})
        self.command = subject(self.zstd, {"zstd": self.first})
        iconv = records["Libiconv_jll"]
        sha = iconv["providers"][0]["build"]["sha256"]
        self.iconv = subject(iconv, {"libiconv": sha})
        self.charset = subject(iconv, {"libcharset": sha})
        self.pair = subject(iconv, {"libiconv": sha, "libcharset": sha})

    def test_missing_candidate_and_missing_evidence(self):
        self.assertEqual(assess(None, [], ["product"])["status"], "Unknown")
        candidate = assess(self.library, [], ["product"])
        self.assertEqual(candidate, {"status": "Candidate", "passed": [], "failed": [], "missing": ["product"]})
        for checks in ([], ["runtime", "runtime"], ["approve"]):
            with self.assertRaises(ValueError):
                assess(self.library, [], checks)

    def test_exact_results_do_not_authorize_or_hide_counterexamples(self):
        passed = observation(self.library)
        failed = observation(self.library, result="fail", reason="A required interface was missing")
        self.assertEqual(assess(self.library, [passed], ["interface"]), {
            "status": "Verified", "passed": [digest(passed)], "failed": [], "missing": [],
        })
        for findings in ([passed, failed], [failed, passed]):
            self.assertEqual(assess(self.library, findings, ["interface", "product"]), {
                "status": "Incompatible", "passed": [digest(passed)], "failed": [digest(failed)],
                "missing": ["product"],
            })
        self.assertEqual(assess(self.library, [failed], ["product"])["status"], "Candidate")

    def test_other_build_version_and_command_stay_outside_scope(self):
        other = subject(self.zstd, {"libzstd": self.second})
        finding = observation(self.library, result="fail")
        changed = deepcopy(self.library)
        changed["jll"]["version"] = "1.5.7+1"
        for scope in (self.command, other, changed):
            self.assertEqual(assess(scope, [finding], ["interface"])["status"], "Candidate")
        self.zstd["providers"][0]["build"]["depends"].append("libnew >=1")
        updated = subject(self.zstd, {"libzstd": self.first})
        previous = observation(self.library, "dependencies")
        self.assertEqual(assess(updated, [previous], ["dependencies"])["status"], "Candidate")

    def test_individual_passes_do_not_verify_the_pair(self):
        findings = [observation(self.iconv), observation(self.charset)]
        self.assertEqual(assess(self.pair, findings, ["interface"])["missing"], ["interface"])
        findings.extend([observation(self.pair), observation(self.charset, result="fail")])
        self.assertEqual(assess(self.pair, findings, ["interface"])["status"], "Incompatible")
        self.assertEqual(assess(self.iconv, findings, ["interface"])["status"], "Verified")

    def test_runtime_requires_exact_combination_and_environment(self):
        single = observation(self.iconv, "runtime", "fail", runtime=RUNTIME)
        records = [observation(self.pair, check) for check in ("interface", "dependencies", "product")]
        records.extend([single, observation(self.pair, "runtime", runtime=RUNTIME)])
        self.assertEqual(assess(self.pair, records, CHECKS, RUNTIME)["status"], "Verified")
        self.assertEqual(assess(self.pair, records, CHECKS)["missing"], ["runtime"])
        for key, value in RUNTIME.items():
            changed = {**RUNTIME, key: "d" * 64 if key == "environment" else value + "2"}
            with self.subTest(key=key):
                self.assertEqual(assess(self.pair, records, CHECKS, changed)["missing"], ["runtime"])
        records.append(observation(self.pair, "runtime", "fail", runtime=RUNTIME))
        self.assertEqual(assess(self.pair, records, CHECKS, RUNTIME)["status"], "Incompatible")

    def test_rejects_unknown_ambiguous_and_mutually_exclusive_builds(self):
        for choices in ({}, {"bogus": self.first}, {"libzstd": "0" * 64},
                        {"libzstd": self.first, "zstd": self.second}):
            with self.assertRaises(ValueError):
                subject(self.zstd, choices)
        provider = self.zstd["providers"][0]
        provider["matches"][0]["path"] = "lib/wrong"
        with self.assertRaises(ValueError):
            subject(self.zstd, {"libzstd": self.first})
        self.zstd["providers"].append(provider)
        with self.assertRaises(ValueError):
            subject(self.zstd, {"zstd": self.first})

    def test_import_rejects_conflicting_product_identities(self):
        self.assertEqual([p["name"] for p in self.pair["products"]], ["libcharset", "libiconv"])
        for key, value in (("sha256", "0" * 64), ("depends", []), ("url", "https://example.org")):
            changed = deepcopy(self.pair)
            changed["products"][0]["build"][key] = value
            with self.subTest(key=key), self.assertRaises((ValueError, ValidationError)):
                validate_scope(changed)
        self.pair["products"].reverse()
        with self.assertRaises(ValueError):
            validate_scope(self.pair)

    def test_strict_evidence_shape_and_provenance(self):
        finding = observation(self.library)
        for key, value in (
            ("sources", []), ("sources", ["https://user@example.org/data"]),
            ("sources", ["http://example.org"]), ("sources", ["https:///report"]),
            ("method", " "), ("reason", ""), ("observed_at", "2026-02-29T00:00:00Z"),
            ("report_sha256", "bad"), ("check", "runtime"), ("runtime", RUNTIME),
            ("approved", True), ("result", "approved"),
        ):
            with self.subTest(key=key), self.assertRaises((ValueError, ValidationError)):
                load_evidence({"format": 1, "findings": [{**finding, key: value}]})
        with self.assertRaises(ValidationError):
            load_evidence({"format": 1, "findings": [finding, finding]})
