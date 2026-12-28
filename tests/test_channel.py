import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

from mapping.channel import CHANNEL, SOURCE, select_builds


class ChannelSelection(unittest.TestCase):
    def test_exact_channel_size_and_digest_exclusions(self):
        lock = f"""version: 7
environments:
  - conda: {CHANNEL}libignored-1-x.conda
packages:
- conda: {CHANNEL}libz-1-x.conda
  size: 999999
  sha256: {"a" * 64}
- conda: {CHANNEL}libbig-1-x.conda
  size: 1000000
  sha256: {"b" * 64}
- conda: {CHANNEL}libseen-1-x.conda
  size: 5
  sha256: {"c" * 64}
- conda: https://example.org/libother-1-x.conda
  size: 10
  sha256: {"d" * 64}
- conda: {CHANNEL}liba-1-x.conda
  size: 23
  sha256: {"e" * 64}
"""
        self.assertEqual(select_builds(lock, {"c" * 64}),
                         [("liba-1-x", "e" * 64), ("libz-1-x", "a" * 64)])
        with self.assertRaises(ValueError):
            select_builds(lock.replace("a" * 64, "bad"), set())
        with self.assertRaises(ValueError):
            select_builds(lock.replace("version: 7", "version: 8"), set())

    def test_extra_inventories_are_distinct_and_match_schema(self):
        sample = json.loads(Path("sample/inputs.json").read_text())
        extra = json.loads(Path("data/builds.json").read_text())
        schema = json.loads(Path("schema/candidates-v1.json").read_text())
        validator = Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/build"})
        seen = {row["build"]["sha256"] for row in sample["builds"]}
        self.assertEqual(extra["source"], SOURCE)
        self.assertEqual(len(extra["builds"]), 24)
        for item in extra["builds"]:
            build = item["build"]
            validator.validate(build)
            self.assertNotIn(build["sha256"], seen)
            seen.add(build["sha256"])
            self.assertTrue(build["url"].startswith(CHANNEL + "lib"))
        self.assertTrue(any("link_target" in f for b in extra["builds"] for f in b["files"].values()))
