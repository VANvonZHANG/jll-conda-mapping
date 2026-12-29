import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from mapping import exact, trial
from mapping.evidence import digest
from mapping.refresh import read_json
from mapping.review_cache import sync
from test_review_cache import APPROVAL, NOW, POLICY, REVOKE, TARGET, bundle, verify


class Trial(unittest.TestCase):
    def setUp(self):
        pairs = exact.pairs()
        self.pair, = [p for p in pairs.values() if p["scope"]["products"][0]["name"] == "libzstd"
                      and p["assessment"]["status"] == "Verified"]
        self.env = {"system": "Linux", "machine": "x86_64", "libc": ["glibc", "2.36"],
                    "input": "f" * 64, "julia": {"executable": "b" * 64}, "caller": "a" * 64}
        self.spec = trial.plan(self.pair, self.env)
        self.runs = {side: dict(status="ok", output_sha256=self.env["input"], loaded_sha256=sha,
                                julia_version="1.12.7", negative_rejected=True)
                     for side, sha in self.spec["files"].items()}
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.probe = self.enterContext(patch("mapping.julia_probe.probe"))

    def summarized(self):
        return trial.summarize(self.pair, self.spec, self.runs, "2026-12-29T00:00:00Z")

    def test_default_and_missing_julia_never_launch_a_runtime(self):
        for args in ([], ["--julia", str(self.root / "missing")]):
            with patch("sys.argv", ["trial", *args]), redirect_stdout(io.StringIO()) as log:
                trial.main()
            self.assertEqual(json.loads(log.getvalue())["status"], "Unknown")
        self.probe.assert_not_called()

    def test_preflight_rejects_drift_wrong_files_and_foreign_targets(self):
        libraries = {side: self.root / side for side in trial.SIDES}
        with patch("mapping.trial.environment", return_value=self.env):
            def run(expected):
                return trial.execute(self.pair, self.spec, self.root, libraries, expected)

            with self.assertRaises(ValueError):
                run("a" * 64)
            stopped = run(digest(self.spec))
            self.assertEqual(stopped["status"], "Unknown")
            self.assertEqual(trial.replay(self.pair, self.spec, stopped), stopped)
            self.assertNotIn("finding", stopped)
            for path in libraries.values():
                path.write_bytes(b"wrong")
            self.assertIn("differs", run(digest(self.spec))["report"]["stopped"])
            self.env["machine"] = "aarch64"
            self.assertIn("Outside", run(digest(self.spec))["report"]["stopped"])
        self.probe.assert_not_called()

    def test_scoped_execution_checks_both_inputs_and_replays_the_result(self):
        libraries = {side: self.root / side for side in trial.SIDES}
        for side, path in libraries.items():
            path.write_bytes(side.encode())
            self.pair["report"][side]["file_sha256"] = trial.file_hash(path)
            self.runs[side]["loaded_sha256"] = trial.file_hash(path)
        spec = trial.plan(self.pair, self.env)
        self.probe.side_effect = lambda julia, path: self.runs[path.name]
        with patch("mapping.trial.environment", return_value=self.env):
            result = trial.execute(self.pair, spec, self.root, libraries, digest(spec))
        self.assertEqual(result["status"], "Verified")
        self.assertEqual(result["report"]["transfer"]["body_bytes"], 0)
        self.assertGreater(spec["provider_archive_bytes"], 0)
        self.assertEqual(trial.replay(self.pair, spec, result), result)

    def test_native_failure_missing_dependency_and_wrong_loaded_identity_stay_unknown(self):
        for side, changes in (("native", {"status": "failed"}), ("provider", {"status": "unknown"}),
                              ("provider", {"julia_version": "1.13.2"}), ("provider", {"loaded_sha256": "0" * 64})):
            with self.subTest(side=side, changes=changes), patch.dict(self.runs[side], changes):
                result = self.summarized()
                self.assertEqual(result["status"], "Unknown")
                self.assertNotIn("finding", result)

    def test_output_and_negative_control_failures_are_counterexamples(self):
        for changes in ({"negative_rejected": False}, {"output_sha256": "a" * 64}, {"status": "failed"}):
            with patch.dict(self.runs["provider"], changes):
                result = self.summarized()
                self.assertEqual(result["status"], "Incompatible")
                self.assertEqual(result["finding"]["result"], "fail")

    def test_replay_binds_observations_environment_and_workload(self):
        result = self.summarized()
        self.assertEqual(result["status"], "Verified")
        self.assertEqual(result["approval"], "unchecked")
        self.assertIsNone(result["report"]["transfer"]["savings_bytes"])
        self.assertEqual(trial.replay(self.pair, self.spec, result), result)
        other = deepcopy(self.spec)
        other["environment"]["caller"] = "9" * 64
        with self.assertRaises(ValueError):
            trial.replay(self.pair, other, result)
        result["report"]["runs"]["provider"]["negative_rejected"] = False
        with self.assertRaises(ValueError):
            trial.replay(self.pair, self.spec, result)
        self.probe.assert_not_called()

    def test_unrelated_and_revoked_approvals_cannot_authorize_reuse(self):
        result = self.summarized()
        with patch("mapping.review_cache.verify_bundle", side_effect=verify):
            snapshot = sync(self.root, bundle(), POLICY, NOW)
            args = (self.pair, result, self.root, POLICY, snapshot, TARGET, NOW)
            self.assertNotEqual(APPROVAL["scope"], self.pair["scope"])
            self.assertEqual(trial.decision(*args), "Unknown")
            sync(self.root, bundle(2, revocations=[REVOKE]), POLICY, NOW)
            self.assertEqual(trial.decision(*args), "Revoked")

    def test_recorded_trial_is_offline_and_cannot_review_or_execute(self):
        with patch("mapping.trial.environment", side_effect=AssertionError), \
                patch("sys.argv", ["trial", "--recorded"]), redirect_stdout(io.StringIO()) as log:
            trial.main()
        result = json.loads(log.getvalue())
        self.assertEqual(result["recorded_status"], "Verified")
        self.assertEqual(result["archive_body_bytes"], {"native": 680429, "provider": 601301})
        self.assertEqual(result["total_archive_body_bytes"], 1281730)
        self.assertEqual(result["local_environment"], "unchecked")
        self.assertEqual(result["approval"], "unchecked")
        self.assertIsNone(result["savings_bytes"])
        for options in (["--julia", "julia"], ["--execute"], ["--replay", "file"],
                        ["--review", "cache", "policy", "snapshot", "approval"]):
            with patch("sys.argv", ["trial", "--recorded", *options]), patch("sys.stderr", io.StringIO()), \
                    self.assertRaises(SystemExit) as rejected:
                trial.main()
            self.assertEqual(rejected.exception.code, 2)
        self.probe.assert_not_called()

    def test_recorded_trial_rejects_drift_in_workload_receipt_and_observations(self):
        saved = read_json("qualification/trial/result.json")
        receipt = read_json("qualification/trial/receipt.json")
        with patch("mapping.julia_probe.MESSAGE", b"new workload"), self.assertRaises(ValueError):
            trial.recorded(self.pair, saved, receipt)
        with patch.dict(receipt["archives"]["native"], body_bytes=680430), self.assertRaises(ValueError):
            trial.recorded(self.pair, saved, receipt)
        with patch.dict(self.pair["report"]["provider"], sha256="0" * 64), self.assertRaises(ValueError):
            trial.recorded(self.pair, saved, receipt)
        for altered in ({}, dict(saved, approval="Approved"), dict(saved, report_sha256="0" * 64)):
            with self.assertRaises(ValueError):
                trial.recorded(self.pair, altered, receipt)
        report = saved["report"]
        report["runs"]["provider"]["loaded_sha256"] = "0" * 64
        changed = trial.summarize(self.pair, report["plan"], report["runs"], report["observed_at"])
        with self.assertRaises(ValueError):
            trial.recorded(self.pair, changed, receipt)

    def test_replay_rejects_self_consistent_but_impossible_observations(self):
        self.runs["provider"]["reason"] = "Malformed frame accepted"
        with self.assertRaises(ValueError):
            trial.replay(self.pair, self.spec, self.summarized())
        stopped = trial.summarize(self.pair, self.spec, {}, "2026-12-29T00:00:00Z",
                                  stopped="Outside the Linux x86-64 glibc target")
        with self.assertRaises(ValueError):
            trial.replay(self.pair, self.spec, stopped)
