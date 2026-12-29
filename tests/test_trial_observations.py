import hashlib
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from mapping import julia_probe
from mapping.trial_observations import validate


class TrialObservations(unittest.TestCase):
    def setUp(self):
        self.sha = hashlib.sha256(julia_probe.MESSAGE).hexdigest()
        self.arm = dict(status="ok", julia_version="1.12.7", loaded_sha256="a" * 64,
                        output_sha256=self.sha, negative_rejected=True)
        self.report = dict(plan={"environment": {"input": self.sha}}, observed_at="2026-12-29T00:00:00Z",
                           runs={"native": self.arm, "provider": self.arm.copy()},
                           transfer={"reader_requests": 0, "body_bytes": 0, "savings_bytes": None})

    def test_probe_outcomes_survive_replay(self):
        prefix = "1.13.0-rc1+0\n" + "b" * 64 + "\n"
        path = Path(__file__)
        for output, code in (("", 1), ("1.12.7", 1), (prefix, 1), (prefix, 0),
                             (prefix + "0" * 64 + "\nfalse", 0), (prefix + self.sha + "\nfalse", 0),
                             (prefix + self.sha + "\ntrue", 0)):
            process = subprocess.CompletedProcess([], code, stdout=output.encode())
            with self.subTest(output=output, code=code), patch("subprocess.run", return_value=process):
                self.report["runs"]["provider"] = julia_probe.probe(path, path)
                validate(self.report)
        for error in (OSError(), subprocess.TimeoutExpired([], 30)):
            with self.subTest(error=error), patch("subprocess.run", side_effect=error):
                self.report["runs"]["provider"] = julia_probe.probe(path, path)
                validate(self.report)

    def test_stopped_reports_have_a_known_reason_and_no_arms(self):
        for reason in ("Outside the Linux x86-64 glibc target", "File differs from the static comparison",
                       "Missing library input"):
            validate(dict(self.report, runs={}, stopped=reason))
            with self.assertRaises(ValueError):
                validate(dict(self.report, stopped=reason))
        for changes in (dict(runs={}, stopped="other"), dict(runs={}), dict(runs=[]),
                        dict(runs={"native": self.arm}), dict(runs=dict(self.report["runs"], extra=self.arm)),
                        dict(extra=True)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate(dict(self.report, **changes))

    def test_unknown_results_also_require_a_utc_timestamp_to_the_second(self):
        for stamp in (None, "2026-02-29T00:00:00Z", "2026-12-29T00:00:00+00:00", "2026-12-29T00:00:00.0Z"):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                validate(dict(self.report, observed_at=stamp, runs={}, stopped="Missing library input"))

    def test_impossible_probe_records_are_rejected(self):
        for changes in (dict(reason=None), dict(extra=True), dict(status="failed"), dict(julia_version="1.2.x"),
                        dict(julia_version="1.2.3..."), dict(julia_version="1.2.3-rc_1"), dict(loaded_sha256="B" * 64),
                        dict(output_sha256="0" * 64), dict(output_sha256=None), dict(negative_rejected=None),
                        dict(negative_rejected=1), dict(negative_rejected=False),
                        dict(status="failed", reason="Round trip changed the input"),
                        dict(status="failed", reason="Round trip changed the input", output_sha256="bad"),
                        dict(status="failed", reason="Malformed frame accepted"),
                        dict(status="failed", reason="Library workload failed"),
                        dict(status="unknown", reason="Library or dependency unavailable"),
                        dict(status="unknown", reason="Malformed probe output", output_sha256=None)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.report["runs"]["provider"] = dict(self.arm, **changes)
                validate(self.report)
