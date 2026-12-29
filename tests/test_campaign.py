import io
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from mapping.campaign import advance, queue
from mapping.manifest_batch import replay, snapshot
from mapping.refresh import stage
from test_metadata import URL, archive
from test_priority import pin


class Campaign(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.work, self.out = root / "private", root / "results"
        self.selection = {"counts": {"locks": {"exact": 2, "noarch": 1}, "skipped": {"incomplete": 1}}}
        self.data = archive()
        self.builds = dict(pin(i, fmt="conda" if i in (0, 32) else "tar.bz2", locked=True)
                           for i in range(33))
        for build in self.builds.values():
            build["size"] = len(self.data)
            if build["url"].endswith(".conda"):
                suffix = "x_0" if build["build"] == "0" else "x_1"
                build.update(build=suffix, url=URL.replace("x_0", suffix))
        self.send = self.enterContext(patch("urllib.request.OpenerDirector.open", side_effect=self.serve))
        self.enterContext(patch("mapping.campaign.LIMITS", dict(
            requests=4, body_bytes=8192, storage_bytes=64000, seconds=30)))

    def serve(self, request, timeout):
        start, end = map(int, request.get_header("Range")[6:].split("-"))
        data = self.data if request.full_url == URL else self.data.replace(b"x_0", b"x_1")
        response = io.BytesIO(data[start:end + 1])
        response.status = 206
        response.headers = {"Content-Range": f"bytes {start}-{end}/{len(self.data)}"}
        return response

    def run_page(self, page, grant=1, seeds=()):
        return advance(self.selection, self.builds, seeds, self.work, self.out, page, grant)

    def test_concurrent_starts_resume_and_deduplicate(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.run_page, [0, 0]))
        self.assertEqual(results[0]["spent"], results[1]["spent"])
        self.assertEqual(self.send.call_count, 3)
        self.assertEqual(results[0]["queue"]["pending_locked"], 1)
        self.assertEqual(results[0]["queue"]["legacy"], 31)
        partial = self.run_page(1)
        self.assertIsNone(partial["queue"]["next_page"])
        self.assertEqual(partial["queue"]["resume_page"], "page-1")
        self.assertEqual(partial["spent"]["requests"], 4)
        self.assertFalse((self.out / "page-1").exists())
        self.assertEqual(self.run_page(1)["batch"]["cost"]["requests"], 0)
        with self.assertRaises(ValueError):
            self.run_page(1, 3)
        done = self.run_page(1, 2)
        self.assertEqual(done["queue"]["pending"], 0)
        self.assertEqual(done["spent"]["requests"], 7)
        self.assertEqual(self.send.call_count, 7)
        replay(self.out / "page-1", self.selection, self.builds)
        (self.out / "page-0" / "declarations.json").write_text("{}")
        with self.assertRaises(ValueError):
            self.run_page(1, 2)
        self.assertEqual(self.send.call_count, 7)

    def test_seed_failure_is_not_read_again(self):
        seed = self.work.parent / "seed"
        sha = max(self.builds)
        rows = {sha: {"reason": "HTTP 429"}}
        stage(seed, snapshot(self.selection, {sha: self.builds[sha]}, 1, rows))
        result = self.run_page(1, seeds=[seed, seed])
        self.assertEqual(result["queue"], queue(self.selection, self.builds, rows))
        self.assertEqual(result["queue"]["failed"], 1)
        self.assertEqual(result["queue"]["next_page"], 0)
        with self.assertRaises(ValueError):
            self.run_page(0)
        self.send.assert_not_called()

    def test_interrupted_page_rejects_drift_and_lost_state(self):
        advance(self.selection, self.builds, [], self.work, self.out, 1, 1, requests=1)
        with self.assertRaises(ValueError):
            self.run_page(0)
        with patch("mapping.campaign.LIMITS", {"requests": 180}), self.assertRaises(ValueError):
            self.run_page(1)
        with patch("mapping.metadata_cache.READER_VERSION", 7), self.assertRaises(ValueError):
            self.run_page(1)
        self.selection["revision"] = 2
        with self.assertRaises(ValueError):
            self.run_page(1)
        self.selection.pop("revision")
        ledger = self.work / "ledger.json"
        ledger.write_text(ledger.read_text().replace('"grant": 1', '"grant": 2'))
        with self.assertRaises(ValueError):
            self.run_page(1)
        ledger.unlink()
        with self.assertRaises(ValueError):
            self.run_page(1)
        self.assertEqual(self.send.call_count, 1)
