import json
import tempfile
import unittest
from pathlib import Path

from mapping.publish import ROOT, encode
from mapping.refresh import stage
from mapping.verify import verify_stage


class Verification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        inputs = [Path("data") / name for name in ("general.json", "scans.json", "channel.json")]
        cls.files = {str(path): path.read_bytes() for path in inputs + list(ROOT.rglob("*.json"))}

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "next"
        stage(self.root, self.files)

    def test_offline_check_and_catalog_corruption(self):
        self.assertEqual(verify_stage(self.root), self.files)
        catalog = self.root / ROOT / "index.json"
        broken = json.loads(catalog.read_bytes())
        broken["lookup"]["build"].clear()
        catalog.write_bytes(encode(broken))
        with self.assertRaisesRegex(ValueError, "offline replay"):
            verify_stage(self.root)

    def test_rejects_non_metadata_even_in_unreferenced_inputs(self):
        general = json.loads(self.files["data/general.json"])
        scans = json.loads(self.files["data/scans.json"])
        channel = json.loads(self.files["data/channel.json"])
        uuid = next(iter(scans["scans"]))
        general["packages"][uuid]["approval"] = True
        channel["builds"][0]["files"]["bin/other"] = {"content": "unrelated"}
        del scans["scans"][uuid]
        for name, value in (("general", general), ("scans", scans), ("channel", channel)):
            key = f"data/{name}.json"
            path = self.root / key
            path.write_bytes(encode(value))
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_stage(self.root)
            path.write_bytes(self.files[key])

    def test_unchanged_archive_cannot_lose_unmatched_files(self):
        channel = json.loads(self.files["data/channel.json"])
        referenced = json.loads(self.files["mappings/v1/index.json"])["lookup"]["build"]
        item = next(item for item in channel["builds"]
                    if item["files"] and item["build"]["sha256"] not in referenced)
        item["files"].clear()
        (self.root / "data/channel.json").write_bytes(encode(channel))
        with self.assertRaisesRegex(ValueError, "immutable archive"):
            verify_stage(self.root)

    def test_unknown_files_and_symlinks_fail_closed(self):
        extra = self.root / "extra.json"
        extra.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "offline replay"):
            verify_stage(self.root)
        extra.unlink()
        extra.symlink_to(self.root / "data/channel.json")
        with self.assertRaisesRegex(ValueError, "file type"):
            verify_stage(self.root)
