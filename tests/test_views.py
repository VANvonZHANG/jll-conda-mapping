import copy
import hashlib
import json
import tempfile
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from jsonschema import ValidationError

from mapping.publish import ROOT, render, validate, views
from mapping.query import lookup

REVISION = "7" * 40


class PublishedViews(unittest.TestCase):
    def test_offline_replay(self):
        expected = {str(p.relative_to(ROOT)): p.read_bytes() for p in ROOT.rglob("*.json")}
        self.assertEqual(render(), expected)

    def setUp(self):
        self.sample = json.loads(Path("sample/inputs.json").read_text())
        self.jll = next(j for j in self.sample["jlls"] if j["name"] == "HarfBuzz_jll")
        self.sample["jlls"] = [self.jll]
        self.duplicate = dict(self.jll, uuid="a" * 8 + self.jll["uuid"][8:])
        self.duplicate["products"] = [{"name": "other", "kind": "file", "path": "share/other"}]
        self.general = {"general_commit": self.sample["general_commit"], "packages": {}}
        self.snapshot = {"general_commit": self.sample["general_commit"], "scans": {}}
        for jll in (self.jll, self.duplicate):
            self.general["packages"][jll["uuid"]] = {k: jll[k] for k in ("name", "version", "source_tree")}
            self.snapshot["scans"][jll["uuid"]] = {"jll": jll}
        self.extra = {"builds": self.sample["builds"]}
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base = self.root / REVISION / ROOT
        self.rules = self.root / "rules.toml"
        self.rules.write_text("rule = []")
        self.write()

    def write(self):
        for name, blob in views(self.general, self.snapshot, self.sample, self.extra, rules_path=self.rules).items():
            path = self.base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(blob)

    def test_round_trip_and_name_collision(self):
        simple = json.loads((self.base / "conda-forge.json").read_text())
        self.assertEqual(simple, {"HarfBuzz_jll": ["libharfbuzz"]})
        by_name = list(lookup(self.root, REVISION, "jll", "HarfBuzz_jll"))
        self.assertEqual({r["uuid"] for r in by_name}, {self.jll["uuid"], self.duplicate["uuid"]})
        sha = next(b["build"]["sha256"] for b in self.sample["builds"]
                   if b["build"]["name"] == "libharfbuzz")
        build, = lookup(self.root, REVISION, "build", sha)
        product, = lookup(self.root, REVISION, "product", "lib/libharfbuzz.so.0")
        self.assertEqual(build, product)
        self.assertEqual(product["uuid"], self.jll["uuid"])
        self.assertEqual(list(lookup(self.root, REVISION, "build", "0" * 64)), [])

    def test_rule_replay_updates_both_lookups_without_editing_inputs(self):
        item = next(b for b in self.extra["builds"] if b["build"]["name"] == "libharfbuzz")
        digest = item["build"]["sha256"]
        uuid = self.jll["uuid"]
        self.jll["products"] = [{"kind": "library", "name": "lib", "path": "lib/missing.so"}]
        path = "lib/libharfbuzz.so.0"
        rule = f'''[[rule]]
id = "renamed"
action = "alias"
uuid = "{uuid}"
version = "{self.jll['version']}"
source_tree = "{self.jll['source_tree']}"
sha256 = "{digest}"
product = "lib"
path = "{path}"
reason = "Test alternate filename"
source = "https://example.org/issue"
'''
        self.rules.write_text(rule)
        self.write()
        expected = (self.base / "index.json").read_bytes()
        self.write()
        self.assertEqual(expected, (self.base / "index.json").read_bytes())
        self.assertEqual(self.rules.read_text(), rule)
        row, = lookup(self.root, REVISION, "product", path)
        self.assertEqual(row["record"]["automatic"]["status"], "Unknown")
        self.assertEqual(row["record"]["rules"][0]["id"], "renamed")
        self.assertEqual([row], list(lookup(self.root, REVISION, "build", digest)))
        self.assertEqual(json.loads((self.base / "coverage.json").read_text())["complete"], 1)

        self.jll["products"][0]["path"] = path
        self.rules.write_text(rule.replace('"alias"', '"exclude"').replace(f'path = "{path}"', ''))
        self.write()
        self.assertEqual(list(lookup(self.root, REVISION, "build", digest)), [])
        self.assertEqual(json.loads((self.base / "conda-forge.json").read_text()), {})
        self.assertEqual(json.loads((self.base / "coverage.json").read_text())["candidate"], 0)
        row, = lookup(self.root, REVISION, "product", path)
        self.assertEqual(row["record"]["automatic"]["status"], "Candidate")
        self.assertEqual(row["record"]["status"], "Unknown")

    def test_http_mirror_pins_every_read(self):
        handler = partial(SimpleHTTPRequestHandler, directory=self.root)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                args = (REVISION, "jll", "HarfBuzz_jll")
                self.assertEqual(list(lookup(url, *args)), list(lookup(self.root, *args)))
            finally:
                server.shutdown()
                thread.join()

    def test_mixed_revisions_or_broken_references_fail(self):
        self.snapshot["general_commit"] = "1" * 40
        with self.assertRaisesRegex(ValueError, "Mixed"):
            self.write()
        with self.assertRaisesRegex(ValueError, "commit"):
            list(lookup(self.root, "main", "jll", "HarfBuzz_jll"))
        path = f"conda-forge/{self.jll['uuid'][0]}.json"
        shard = self.base / path
        data = json.loads(shard.read_text())
        data["entries"].clear()
        shard.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "Digest"):
            list(lookup(self.root, REVISION, "jll", "HarfBuzz_jll"))
        index = self.base / "index.json"
        catalog = json.loads(index.read_text())
        catalog["sha256"][path] = hashlib.sha256(shard.read_bytes()).hexdigest()
        index.write_text(json.dumps(catalog))
        with self.assertRaisesRegex(ValueError, "Dangling"):
            list(lookup(self.root, REVISION, "jll", "HarfBuzz_jll"))

    def test_history_and_unscanned_do_not_inflate_coverage(self):
        older = copy.deepcopy(self.jll)
        older["version"] = "0.1.0+0"
        self.sample["jlls"] = [older]
        self.general["packages"][older["uuid"]]["pinned_trees"] = {older["version"]: older["source_tree"]}
        del self.snapshot["scans"][self.jll["uuid"]]
        self.write()
        counts = json.loads((self.base / "coverage.json").read_text())
        self.assertEqual(counts["registered"], 2)
        self.assertEqual(counts["applicable"], 1)
        self.assertEqual(counts["unscanned"], 1)
        self.assertEqual(counts["candidate"], 0)
        self.assertEqual(counts["historical_records"], 1)

    def test_wrong_but_existing_target(self):
        index = self.base / "index.json"
        catalog = json.loads(index.read_text())
        catalog["lookup"]["jll"]["Wrong_jll"] = [self.jll["uuid"]]
        catalog["lookup"]["product"]["lib/other.so"] = [self.jll["uuid"]]
        catalog["lookup"]["build"]["b" * 64] = [self.jll["uuid"]]
        index.write_text(json.dumps(catalog))
        for kind, key in [("jll", "Wrong_jll"), ("product", "lib/other.so"), ("build", "b" * 64)]:
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "reference"):
                list(lookup(self.root, REVISION, kind, key))

    def test_schema_is_selected_by_filename(self):
        for filename in ["index.json", "coverage.json", "conda-forge/f.json"]:
            with self.subTest(filename=filename), self.assertRaises(ValidationError):
                validate({filename: b"{}"})

    def test_coverage_denominators_and_references(self):
        counts = json.loads((ROOT / "coverage.json").read_text())
        self.assertEqual(counts["registered"], sum(counts[key] for key in
                         ("applicable", "inapplicable", "pending", "unscanned")))
        self.assertEqual(counts["applicable"], counts["candidate"] + counts["no_match"])
        self.assertEqual(counts["candidate"], counts["complete"] + counts["partial_only"])
        catalog = json.loads((ROOT / "index.json").read_text())
        rows = {}
        for path, digest in catalog["sha256"].items():
            data = (ROOT / path).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            if path.startswith("conda-forge/"):
                for uuid, row in json.loads(data)["entries"].items():
                    self.assertEqual(path, f"conda-forge/{uuid[0]}.json")
                    self.assertEqual(row["uuid"], uuid)
                    rows[uuid] = row
        self.assertEqual(len(rows), counts["registered"])
        for name, uuids in catalog["lookup"]["jll"].items():
            for uuid in uuids:
                self.assertEqual(rows[uuid]["name"], name)
