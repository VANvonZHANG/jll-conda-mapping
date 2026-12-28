import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mapping.comparison import compare, main
from mapping.projects import replay
from mapping.publish import encode
from mapping.refresh import read_json


OWNER = "a" * 64
LEGACY = "b" * 64


def sample():
    return {
        "pins": {"org/repo": {"commit": "revision"}},
        "projects": {"org/repo": {
            "jlls": {"tree": []}, "bundled": [],
            "environments": {"first": [OWNER], "second": [OWNER, LEGACY]},
        }},
        "jlls": {"tree": {
            "name": "Tool_jll", "version": "1.0+0", "source_tree": "tree",
            "artifact_tree": "shared", "archive": {"bytes": 150},
            "products": [{"name": "tool", "path": "bin/tool", "kind": "executable"}],
        }},
        "builds": {
            OWNER: {"name": "tool", "url": "tool.conda", "sha256": OWNER, "size": 1000,
                    "files": {"bin/tool": {"executable": True}}},
            LEGACY: {"name": "old", "url": "old.tar.bz2", "sha256": LEGACY, "size": 200, "files": {}},
        },
    }


def readings(*, hit=False):
    return (
        {OWNER: {"paths": {"bin/tool": "hardlink", "share/unrelated": "hardlink"}},
         LEGACY: {"reason": "Unsupported archive format"}},
        {OWNER: {"requests": 0 if hit else 3, "body_bytes": 0 if hit else 120, "cache_hit": hit},
         LEGACY: {"requests": 0, "body_bytes": 0, "cache_hit": False}},
    )


class Comparison(unittest.TestCase):
    def test_collect_and_replay_binds_the_original_locks_and_filters_paths(self):
        snapshot = sample()
        with tempfile.TemporaryDirectory() as scratch, patch("sys.stdout", new_callable=io.StringIO):
            root = Path(scratch)
            for name, data in (("pins", snapshot["pins"]), ("inputs", snapshot), ("report", replay(snapshot))):
                (root / f"{name}.json").write_bytes(encode(data))
            dest = root / "comparison"
            with (
                patch("mapping.comparison.ROOT", root),
                patch("mapping.comparison.observations", side_effect=[readings(), readings(hit=True)]),
                patch("sys.argv", ["compare-projects", "--collect", str(dest)]),
            ):
                main()
                with patch("sys.argv", ["compare-projects"]):
                    main()
                    inputs = read_json(dest / "inputs.json")
                    self.assertEqual(inputs["cold"][OWNER]["paths"], {"bin/tool": "hardlink"})
                    report = read_json(dest / "report.json")
                    self.assertEqual(report["cold"]["totals"]["shared"], 2)
                    self.assertEqual(report["traffic"]["cold"]["conda"]["requests"], 3)
                    self.assertEqual(report["traffic"]["warm"]["conda"]["cache_hits"], 1)
                    self.assertEqual(report["baseline"]["candidate_archive_bytes"], 150)
                    self.assertIsNone(report["measured_savings_bytes"])
                    for key in ("archive_verification", "approval", "binary", "runtime"):
                        self.assertEqual(report[key], "unchecked")
                    inputs["baseline_sha256"] = "0" * 64
                    (dest / "inputs.json").write_bytes(encode(inputs))
                    with self.assertRaisesRegex(ValueError, "differs"):
                        main()

    def test_failure_and_retry_remain_separate(self):
        snapshot = sample()
        cold = readings()
        cold[0][OWNER] = {"reason": "Error reading /private/file"}
        files = compare(snapshot, replay(snapshot), cold, readings())
        self.assertNotIn(b"/private", files["inputs.json"])
        report = json.loads(files["report.json"])
        self.assertEqual(report["cold"]["totals"]["verified_only"], 2)
        self.assertEqual(report["traffic"]["cold"]["conda"]["failures"], 1)
        self.assertEqual(report["traffic"]["cold"]["tar.bz2"]["failures"], 0)
        self.assertEqual(report["warm"]["totals"]["shared"], 2)
        self.assertFalse(report["warm"]["same_as_cold"])

    def test_reject_incomplete_or_inconsistent_measurements(self):
        snapshot = sample()
        for mutate in (
            lambda cold, warm: cold[0].pop(LEGACY),
            lambda cold, warm: cold[1][OWNER].update(requests=-1),
            lambda cold, warm: cold[1][OWNER].update(body_bytes=True),
            lambda cold, warm: cold[1][LEGACY].update(requests=1),
            lambda cold, warm: warm[1][OWNER].update(body_bytes=1),
            lambda cold, warm: warm[0][OWNER].update(paths={}),
        ):
            cold, warm = readings(), readings(hit=True)
            mutate(cold, warm)
            with self.assertRaises(ValueError):
                compare(snapshot, replay(snapshot), cold, warm)


class LockedComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = read_json("projects/comparison/report.json")
        cls.builds = read_json("projects/inputs.json")["builds"]

    def row(self, project, name, environment="default"):
        rows = self.report["cold"]["projects"][project][environment]["rows"]
        return next(row for row in rows if row["name"] == name)

    def test_evidence_is_scoped_to_project_and_environment(self):
        rows = [self.row(repo, "Libuuid_jll") for repo in (
            "Deltares/Wflow.jl", "Deltares/Ribasim", "RUB-EP1/amplitude-serialization",
        )]
        self.assertEqual({r["callers"][0]["name"] for r in rows}, {"Fontconfig_jll"})
        owners = {hit["owner"] for r in rows for hit in r["declared"]}
        self.assertEqual(len(owners), 1)
        coupled = self.row("Deltares/Ribasim", "Libuuid_jll", "wflow-coupled")
        self.assertNotIn(coupled["declared"][0]["owner"], owners)
        row = self.row("Deltares/Wflow.jl", "HarfBuzz_jll")
        self.assertEqual(len({hit["product"] for hit in row["declared"]}), 3)
        self.assertEqual({self.builds[h["owner"]]["name"] for h in row["declared"]}, {"libharfbuzz"})
        for project in ("Deltares/Wflow.jl", "Deltares/Ribasim", "gabrielantao/WaveFE"):
            row = self.row(project, "HDF5_jll")
            self.assertIn("mpi", row["reason"])
            self.assertEqual(row["declared"], [])

    def test_owner_denominator_and_unsupported_archives(self):
        report = self.report
        cold = report["cold"]
        self.assertEqual(len(cold["projects"]), 5)
        self.assertEqual(sum(map(len, cold["projects"].values())), 6)
        self.assertEqual(cold["totals"]["rows"], 482)
        self.assertEqual(cold["totals"]["shared"] + cold["totals"]["verified_only"], 162)
        self.assertEqual(report["baseline"]["candidate_trees"], 29)
        self.assertEqual(cold["totals"]["alternate_path_same_owner"], 108)
        self.assertEqual(cold["totals"]["alternate_path_other_chain_owner"], 13)
        for traffic in report["traffic"].values():
            self.assertEqual(sum(g["builds"] for g in traffic.values()), 538)
            self.assertEqual(traffic["tar.bz2"]["listed"], 0)
            self.assertEqual(traffic["tar.bz2"]["unchecked"], {"Unsupported archive format": 51})
