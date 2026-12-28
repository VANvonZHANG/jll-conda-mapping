import json
import tempfile
import unittest
from compression import zstd
from pathlib import Path
from unittest.mock import patch

from mapping import select_builds as selector
from mapping.conda_census import collect
from mapping.refresh import stage
from test_conda_census import example


class SelectBuilds(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.index = self.root / "index.zst"
        data = json.loads(example())
        data["packages.conda"]["libdemo-1.0-x_2.conda"]["sha256"] = "c" * 64
        self.index.write_bytes(zstd.compress(json.dumps(data).encode()))
        self.digest = selector.digest(self.index.read_bytes())
        self.enterContext(patch.object(selector, "baseline", return_value=({"builds": {}},)))
        self.enterContext(patch("mapping.conda_census.fetch_index", side_effect=AssertionError))

    def test_local_index_requires_digest(self):
        for pin in (None, "0" * 64):
            with self.assertRaises(ValueError):
                collect(pin, index_path=self.index)

    def test_selection_is_bound_to_the_census_and_records(self):
        archives = {}
        meta, releases = collect(self.digest, archives=archives, index_path=self.index)
        self.assertEqual(archives["old-1.0-x_1.conda"], "removed")
        dest = self.root / "selected"
        files = selector.snapshot(meta, releases, archives, {})
        stage(dest, files)
        report, builds = selector.load_selection(dest)
        self.assertEqual(report["index_sha256"], self.digest)
        self.assertEqual(len(builds), 2)
        meta["source"]["body_sha256"] = "0" * 64
        other = selector.snapshot(meta, releases, archives, {})
        for name, content in (
            ("selection/records.json", files["selection/records.json"].replace(b"100", b"101")),
            ("selection/extra", b""),
            ("selection/report.json", other["selection/report.json"]),
        ):
            (dest / name).write_bytes(content)
            with self.assertRaises(ValueError):
                selector.load_selection(dest)
            (dest / name).unlink()
            if name in files:
                (dest / name).write_bytes(files[name])
