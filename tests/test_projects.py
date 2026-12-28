import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mapping.projects import main, replay
from mapping.refresh import read_json
from test_project_julia import source
from test_readers import demo_archive
from test_tree import ARTIFACTS, ENTRY, UUID


class CollectProjects(unittest.TestCase):
    def test_collect_and_replay_the_same_inputs(self):
        build = demo_archive("julia")
        url = "https://conda.anaconda.org/conda-forge/linux-64/julia-1-x_0.conda"
        lock = {
            "version": 7, "packages": [{"conda": url, "size": len(build),
                                        "sha256": hashlib.sha256(build).hexdigest()}],
            "environments": {"default": {"packages": {"linux-64": [{"conda": url}]}}},
        }
        tree = ENTRY["source_tree"]
        files = {
            "pixi.lock": json.dumps(lock).encode(),
            "Project.toml": f'[deps]\nDemo_jll = "{UUID}"'.encode(),
            "Manifest.toml": (f'[[deps.Demo_jll]]\nuuid = "{UUID}"\nversion = "1.2.3"\n'
                              f'git-tree-sha1 = "{tree}"').encode(),
        }
        commit = "a" * 40
        blobs = {p: hashlib.sha1(f"blob {len(b)}\0".encode() + b).hexdigest() for p, b in files.items()}
        remote = {f"https://raw.githubusercontent.com/org/example/{commit}/{p}": b for p, b in files.items()}
        remote[url] = build
        remote[f"https://storage.julialang.net/package/{UUID}/{tree}"] = source(ARTIFACTS)
        with tempfile.TemporaryDirectory() as scratch, patch("sys.stdout", new_callable=io.StringIO):
            root = Path(scratch)
            dest = root / "stage"
            (root / "pins.json").write_text(json.dumps({"org/example": {"commit": commit, "files": blobs}}))
            with (
                patch("mapping.projects.ROOT", root),
                patch("mapping.projects.download", remote.__getitem__),
                patch("sys.argv", ["projects", "--collect", str(dest), "--verify-archives"]),
            ):
                main()
                main()
            self.assertEqual({p.name for p in dest.iterdir()}, {"report.json", "inputs.json", "pins.json"})
            self.assertEqual(read_json(dest / "report.json")["totals"]["complete"], 1)
            online = root / "listings"
            allowed = {k: v for k, v in remote.items() if k.startswith("https://raw.githubusercontent.com/")}
            with (
                patch("mapping.projects.ROOT", dest),
                patch("mapping.projects.download", allowed.__getitem__),
                patch("mapping.metadata.build_opener") as opener,
                patch("sys.argv", ["projects", "--collect", str(online)]),
            ):
                opener.return_value.open.side_effect = TimeoutError("sensitive text")
                main()
                request = opener.return_value.open.call_args.args[0]
                self.assertTrue(request.get_header("Range"))
                self.assertEqual(read_json(online / "declarations.json"), {
                    hashlib.sha256(build).hexdigest(): {"reason": "Metadata unavailable"},
                })
                self.assertIn("jll", read_json(online / "identities.json")["scans"][tree])
            with patch("mapping.projects.ROOT", dest), patch("sys.argv", ["projects"]):
                main()
                (dest / "report.json").write_bytes(b"{}")
                with self.assertRaisesRegex(ValueError, "differs"):
                    main()


def sample():
    return {
        "pins": {"org/repo": {"commit": "revision"}},
        "projects": {"org/repo": {
            "jlls": {"src": [{"name": "client"}]}, "bundled": [],
            "environments": {"full": ["links", "library"], "other": ["links"]},
        }},
        "jlls": {"src": {
            "name": "Example_jll", "version": "1.0+0", "source_tree": "src",
            "artifact_tree": "shared", "archive": {"bytes": 150},
            "products": [
                {"name": "example", "path": "lib/example.so", "kind": "library"},
                {"name": "tool", "path": "bin/tool", "kind": "executable"},
            ],
        }},
        "builds": {
            "links": {"name": "links", "url": "links.conda", "sha256": "links", "files": {
                "lib/example.so": {"link_target": "libexample.so.2"},
                "bin/tool": {"executable": True},
            }},
            "library": {"name": "library", "url": "library.conda", "sha256": "library",
                        "files": {"lib/libexample.so.2": {"executable": False}}},
        },
    }


class ProjectReplay(unittest.TestCase):
    def test_link_chains_stay_in_their_environment(self):
        report = replay(sample())
        envs = report["projects"]["org/repo"]["environments"]
        full, other = [envs[name]["rows"][0] for name in ("full", "other")]
        self.assertEqual(full["coverage"], "complete")
        self.assertEqual([hop["owner"] for hop in full["matches"][0]["chain"]], ["links", "library"])
        self.assertEqual(other["coverage"], "partial")
        self.assertEqual(other["missing"], ["example"])
        self.assertEqual(envs["other"]["totals"]["candidate_archive_bytes"], 0)
        self.assertEqual(report["totals"]["candidates"], 2)
        self.assertIsNone(report["totals"]["measured_savings_bytes"])

    def test_conflicting_paths_never_pick_an_arbitrary_owner(self):
        snapshot = sample()
        snapshot["builds"]["library"]["files"]["bin/tool"] = {"executable": True}
        env = replay(snapshot)["projects"]["org/repo"]["environments"]["full"]
        self.assertEqual(env["conflicting_paths"], ["bin/tool"])
        self.assertEqual(env["rows"][0]["missing"], ["tool"])
        self.assertEqual(env["totals"]["partial"], 1)

    def test_shared_tree_counts_once_even_across_distinct_source_trees(self):
        snapshot = sample()
        snapshot["projects"]["org/repo"]["jlls"]["second"] = []
        snapshot["jlls"]["second"] = dict(snapshot["jlls"]["src"], source_tree="second", name="Other_jll")
        counts = replay(snapshot)["totals"]
        self.assertEqual(counts["complete"], 2)
        self.assertEqual(counts["candidate_archive_bytes"], 150)
        for size in (None, 160):
            snapshot["jlls"]["second"]["archive"] = {"bytes": size}
            counts = replay(snapshot)["totals"]
            self.assertEqual(counts["candidate_archive_bytes"], 0)
            self.assertEqual(counts["unknown_size_trees"], ["shared"])

    def test_wrong_tree_or_owner_digest_fails_replay(self):
        for section, key, field in (("builds", "library", "sha256"), ("jlls", "src", "source_tree")):
            snapshot = sample()
            snapshot[section][key][field] = "changed"
            with self.assertRaises(ValueError):
                replay(snapshot)


class LockedProjects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snapshot = read_json("projects/inputs.json")
        cls.report = replay(cls.snapshot)

    def row(self, project, name, environment="default"):
        rows = self.report["projects"][project]["environments"][environment]["rows"]
        return next(row for row in rows if row["name"] == name)

    def test_coverage_cannot_grant_approval_or_runtime_evidence(self):
        counts = self.report["totals"]
        self.assertEqual(len(self.report["projects"]), 5)
        self.assertEqual(counts["external_jlls"], 482)
        self.assertEqual(counts["external_jlls"], counts["candidates"] + counts["no_match"] + counts["unchecked"])
        self.assertEqual(counts["confirmed_approvals"], 0)
        self.assertEqual(counts["confirmed_usable"], 0)
        self.assertEqual(counts["approval_unchecked"], 482)
        self.assertEqual(counts["runtime_unchecked"], 482)
        self.assertIsNone(counts["measured_savings_bytes"])

    def test_libuuid_repeats_across_projects_but_ribasim_locks_two_builds(self):
        rows = [self.row(repo, "Libuuid_jll") for repo in (
            "Deltares/Wflow.jl", "Deltares/Ribasim", "RUB-EP1/amplitude-serialization",
        )]
        self.assertEqual({r["version"] for r in rows}, {"2.42.4+0"})
        self.assertEqual({r["callers"][0]["name"] for r in rows}, {"Fontconfig_jll"})
        self.assertEqual(len({r["callers"][0]["source_tree"] for r in rows}), 1)
        owners = {r["matches"][0]["owner"] for r in rows}
        self.assertEqual(len(owners), 1)
        self.assertEqual(self.snapshot["builds"][next(iter(owners))]["build"], "hcfc3c73_1")
        coupled = self.row("Deltares/Ribasim", "Libuuid_jll", "wflow-coupled")
        self.assertNotIn(coupled["matches"][0]["owner"], owners)

    def test_harfbuzz_owner_and_unselected_mpi(self):
        row = self.row("Deltares/Wflow.jl", "HarfBuzz_jll")
        self.assertEqual(len(row["matches"]), 3)
        owners = {self.snapshot["builds"][m["owner"]]["name"] for m in row["matches"]}
        self.assertEqual(owners, {"libharfbuzz"})
        for project in ("Deltares/Wflow.jl", "Deltares/Ribasim", "gabrielantao/WaveFE"):
            row = self.row(project, "HDF5_jll")
            self.assertEqual(row["coverage"], "unchecked")
            self.assertIn("mpi", row["reason"])
        self.assertEqual(self.row("RUB-EP1/amplitude-serialization", "Zstd_jll")["version"], "1.5.7+1")
