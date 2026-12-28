import tempfile
import unittest
from pathlib import Path

from mapping.manifest_batch import choose, counts, replay, snapshot
from mapping.project_locks import locked_build
from mapping.refresh import stage


class ManifestBatch(unittest.TestCase):
    def setUp(self):
        self.builds = {}
        for i in range(33):
            sha = f"{i:064x}"
            url = f"https://conda.anaconda.org/conda-forge/linux-64/demo-1-{i}.conda"
            self.builds[sha] = locked_build(url, {"sha256": sha, "size": 4000})
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "batch"

    def test_pages_partition_and_bind_the_selection(self):
        first, last = (choose(self.builds, n) for n in (0, 1))
        self.assertEqual(len(first), 32)
        self.assertEqual(len(last), 1)
        self.assertEqual(first | last, self.builds)
        with self.assertRaises(ValueError):
            choose(self.builds, 2)
        rows = {sha: {"paths": {}} for sha in last}
        self.assertEqual(counts(last, rows)["empty"], 1)
        stage(self.root, snapshot({}, last, 1, rows))
        self.assertEqual(replay(self.root, {}, self.builds), (last, rows))
        with self.assertRaises(ValueError):
            replay(self.root, {"revision": 2}, self.builds)
        with self.assertRaises(ValueError):
            snapshot({}, last, 1, {})
        self.assertEqual(replay(self.root, {}, self.builds), (last, rows))
        (self.root / "unexpected").touch()
        with self.assertRaises(ValueError):
            replay(self.root, {}, self.builds)

    def test_uncertain_results_do_not_become_empty_lists(self):
        one = choose(self.builds, 1)
        sha = next(iter(one))
        self.assertEqual(counts(one, {})["queued"], 1)
        self.assertEqual(counts(one, {sha: {"reason": "HTTP 503"}})["failed"], 1)
        for bad in ({"paths": {"../escape": "hardlink"}}, {"reason": "Unsupported archive format"}):
            with self.assertRaises(ValueError):
                counts(one, {sha: bad})

    def test_work_cannot_overlap_publication(self):
        from mapping.manifest_batch import separate_work
        for work in (self.root, self.root / "private", self.root.parent):
            with self.assertRaises(ValueError):
                separate_work(work, self.root)
        separate_work(self.root.parent / "work", self.root)
