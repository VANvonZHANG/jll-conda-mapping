import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mapping import manifest_batch as batch
from mapping.metadata import Listing
from mapping.priority import priority_order
from mapping.provider_cli import combined
from mapping.refresh import stage
from mapping.selection import candidate


def pin(n, name="demo", *, stamp=1, fmt="conda", recent=True, locked=False):
    sha = f"{n:064x}"
    build = candidate(f"{name}-1-{n}.{fmt}", [sha, 4000, stamp])
    return sha, {**build, "recent": recent, "locked": locked}


class Priority(unittest.TestCase):
    def test_one_per_name_then_timestamp_then_digest(self):
        builds = dict([pin(0, stamp=None), pin(1, stamp=0), pin(2, stamp=2), pin(3, stamp=2),
                       pin(4, "other"), pin(5, locked=True), pin(6, recent=False),
                       pin(7, fmt="tar.bz2"), pin(8, "unrelated"), pin(9)])
        expected = [f"{i:064x}" for i in [2, 4, 3, 1, 0]]
        for order in (builds, dict(reversed(builds.items()))):
            self.assertEqual(priority_order(order, {f"{9:064x}"}, ["other", "demo", "demo"]), expected)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.pilot = self.root / "pilot"
        self.output = self.root / "out"
        self.builds = dict(pin(i) for i in range(65))
        pilot = batch.choose(self.builds, None)
        rows = {sha: {"paths": {"bin/tool": "hardlink"}} for sha in pilot}
        stage(self.pilot, batch.snapshot({}, pilot, None, rows))
        self.scans = {"general_commit": "a" * 40, "scans": {"uuid": {"jll": {
            "name": "Demo_jll", "source_tree": "b" * 40, "products": [
                {"name": "tool", "kind": "executable", "path": "bin/tool"},
                {"name": "x", "kind": "library", "path": "lib/x.so", "soname": "x.so.1"},
            ]}}}}
        self.enterContext(patch.object(batch, "ROOT", self.pilot))
        self.enterContext(patch.object(batch, "pinned_products", return_value=self.scans))
        self.hints = self.enterContext(patch("mapping.priority.priorities", return_value=["demo"]))

    def test_pages_partition_and_recombine_with_pilot(self):
        seen = set(batch.choose(self.builds, None))
        roots = [self.pilot]
        for n, expected in enumerate([32, 1]):
            page = batch.priority_page({}, self.builds, n)
            chosen = batch.choose(self.builds, page)
            self.assertEqual(len(chosen), expected)
            self.assertTrue(seen.isdisjoint(chosen))
            seen.update(chosen)
            roots.append(self.root / str(n))
            rows = {sha: {"paths": {"bin/tool": "hardlink", "lib/x.so": "softlink",
                                    "lib/x.so.1": "hardlink"}} for sha in chosen}
            files = batch.snapshot({}, chosen, page, rows)
            stage(roots[-1], files)
            summary = json.loads(files["report.json"])["priority"]
            self.assertEqual(summary["eligible_builds"], 33)
            self.assertEqual(summary["prior_matches"], 1)
            self.assertEqual(summary["marginal_products"], [["uuid", "x"]])
        self.assertEqual(seen, self.builds.keys())
        self.assertEqual(combined(roots + roots, {}, self.builds)[0], self.builds)
        for number in (True, -1, 2, 0.0):
            with self.assertRaises(ValueError):
                batch.priority_page({}, self.builds, number)

    def test_unrelated_changes_to_hints_and_queries_invalidate_replay(self):
        page = batch.priority_page({}, self.builds, 1)
        chosen = batch.choose(self.builds, page)
        files = batch.snapshot({}, chosen, page, {sha: {"paths": {}} for sha in chosen})
        stage(self.output, files)
        self.assertEqual(json.loads(files["report.json"])["priority"]["marginal_products"], [])
        self.hints.return_value = ["demo", "no-new-build"]
        with self.assertRaises(ValueError):
            batch.replay(self.output, {}, self.builds)
        self.hints.return_value = ["demo"]
        self.scans["scans"]["uuid"]["jll"]["source_tree"] = "c" * 40
        with self.assertRaises(ValueError):
            batch.replay(self.output, {}, self.builds)

    def test_pilot_cannot_be_replaced_by_a_priority_page(self):
        report = self.pilot / "report.json"
        report.write_text(json.dumps({"page": {"priority": 0}}))
        with self.assertRaises(ValueError):
            batch.priority_page({}, self.builds, 0)

    def test_interrupted_cli_never_stages_partial_work(self):
        work = self.root / "work"
        args = ["manifest-batch", "--priority", "1", "--collect", str(self.output), "--work", str(work)]
        self.enterContext(patch.object(batch, "load_selection", return_value=({}, self.builds)))
        self.enterContext(patch("sys.stdout", new_callable=io.StringIO))
        with patch("sys.argv", args + ["--requests", "0"]), self.assertRaisesRegex(SystemExit, "interrupted"):
            batch.main()
        self.assertFalse(self.output.exists())
        with patch("sys.argv", args), patch("mapping.meter.inspect_build", return_value=Listing({}, 0, 0)):
            batch.main()
        with patch("sys.argv", args + ["--requests", "0"]):
            batch.main()
        self.assertEqual(len(batch.replay(self.output, {}, self.builds)[1]), 1)

    def test_collection_cannot_write_inside_its_inputs(self):
        link = self.root / "alias"
        link.symlink_to(self.pilot)
        for work, dest in ((self.root / "work", link / "nested"),
                           (Path("projects/comparison/work"), self.output),
                           (self.root / "work", Path("priority/nested"))):
            args = ["manifest-batch", "--priority", "0", "--work", str(work), "--collect", str(dest)]
            with self.subTest(work=work, dest=dest), patch("sys.argv", args), \
                    patch.object(batch, "load_selection", side_effect=AssertionError("Started collection")):
                with self.assertRaises(ValueError):
                    batch.main()
        self.assertEqual(len(batch.replay(self.pilot, {}, self.builds)[1]), 32)
