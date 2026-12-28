import io
import json
import tarfile
import unittest
from pathlib import Path
from urllib.error import HTTPError

from mapping.registry import census, latest, scan


class Registry(unittest.TestCase):
    def test_numeric_stable_release_order(self):
        versions = {
            "1.2.0+2": {"git-tree-sha1": "a"},
            "1.2.0+10": {"git-tree-sha1": "b"},
            "1.3.0+0": {"git-tree-sha1": "c", "yanked": True},
            "2.0.0-rc1": {"git-tree-sha1": "d"},
        }
        self.assertEqual(latest(versions), {"version": "1.2.0+10", "source_tree": "b"})
        self.assertIn("reason", latest({"1.3.0+0": versions["1.3.0+0"]}))
        self.assertEqual(latest({"1.10.0": {"git-tree-sha1": "e"}, **versions})["version"], "1.10.0")

    def test_registry_paths_and_name_collisions(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for path, content in {
                "Registry.toml": b'''[packages]
a = {name="Demo_jll",path="jll/other/Demo_jll"}
b = {name="Demo_jll",path="jll/D/Demo_jll"}
c = {name="Other",path="O/Other"}''',
                "jll/other/Demo_jll/Versions.toml": b'["1.0.0"]\ngit-tree-sha1="abc"',
            }.items():
                member = tarfile.TarInfo("General-revision/" + path)
                member.size = len(content)
                tar.addfile(member, io.BytesIO(content))
        rows = census(buf.getvalue())
        self.assertEqual(set(rows), {"a", "b"})
        self.assertEqual(rows["a"]["source_tree"], "abc")
        self.assertEqual(rows["b"]["reason"], "No version metadata")

    def test_failed_download_keeps_registered_uuid(self):
        inventory = json.loads(Path("data/general.json").read_text())

        def missing(url):
            raise HTTPError(url, 404, "missing", {}, None)

        result, size = scan(inventory, 1, missing)
        self.assertEqual(size, 0)
        uuid = min(k for k, v in inventory["packages"].items() if "version" in v)
        self.assertEqual(result["scans"], {uuid: {"reason": "HTTP 404"}})

    def test_census_and_snapshot_agree(self):
        inventory = json.loads(Path("data/general.json").read_text())
        snapshot = json.loads(Path("data/scans.json").read_text())
        self.assertEqual(inventory["general_commit"], snapshot["general_commit"])
        selected = {k for k, v in inventory["packages"].items() if "version" in v}
        self.assertEqual(selected, snapshot["scans"].keys())
        for uuid, scan_result in snapshot["scans"].items():
            if "reason" in scan_result:
                self.assertTrue(scan_result["reason"])
                continue
            jll = scan_result["jll"]
            self.assertEqual(jll["uuid"], uuid)
            for field in ("name", "version", "source_tree"):
                self.assertEqual(jll[field], inventory["packages"][uuid][field])
            self.assertTrue(jll["source_url"].endswith(f"/{uuid}/{jll['source_tree']}"))
