import json
import unittest
from pathlib import Path

from mapping.generate import ProductIndex


def inventory(name, digest, files):
    return {"build": {"name": name, "sha256": digest}, "files": files}


LIB, CMD, ALT = ("a" * 64, "b" * 64, "c" * 64)
JLL = {"products": [
    {"name": "engine", "kind": "library", "path": "lib/libdemo.so"},
    {"name": "run", "kind": "executable", "path": "bin/run"},
]}


class SplitProviders(unittest.TestCase):
    def setUp(self):
        self.library = inventory("libdemo", LIB, {"lib/libdemo.so": {"executable": False}})
        self.command = inventory("tools", CMD, {"bin/run": {"executable": True}})

    def test_only_selected_builds_contribute(self):
        index = ProductIndex([self.library, self.command])
        self.assertEqual(index.coverage(JLL, [LIB])["missing"], ["run"])
        self.assertEqual(index.coverage(JLL, [])["coverage"], "none")
        result = index.coverage(JLL, [CMD, LIB])
        self.assertEqual(result["coverage"], "complete")
        self.assertEqual(result["missing"], [])
        self.assertEqual({m["product"]: m["owner"] for m in result["matches"]},
                         {"engine": LIB, "run": CMD})
        self.assertEqual(result, index.coverage(JLL, [LIB, CMD]))
        self.assertEqual([p["coverage"] for p in index.compare(JLL)["providers"]],
                         ["partial", "partial"])

    def test_owners_are_alternatives(self):
        alternative = inventory("other", ALT, self.library["files"])
        index = ProductIndex([self.library, self.command, alternative])
        providers = index.compare(JLL)["providers"]
        self.assertEqual([p["build"]["sha256"] for p in providers], [LIB, CMD, ALT])
        with self.assertRaisesRegex(ValueError, "overlap"):
            index.coverage(JLL, [LIB, CMD, ALT])

    def test_exclusive_and_unknown_builds(self):
        self.command["build"]["name"] = "libdemo"
        index = ProductIndex([self.library, self.command])
        for selection in [[LIB, CMD], [CMD, CMD], [LIB, ALT]]:
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                index.coverage(JLL, selection)

    def test_link_chain_crosses_only_selected_owners(self):
        self.command["files"]["bin/run"] = {"link_target": "../lib/run"}
        self.library["files"]["lib/run"] = {"link_target": "tool"}
        self.library["files"]["lib/tool"] = {"executable": True}
        index = ProductIndex([self.library, self.command])
        self.assertEqual(index.coverage(JLL, [CMD])["coverage"], "none")
        result = index.coverage(JLL, [CMD, LIB])
        self.assertEqual(result["coverage"], "complete")
        self.assertEqual(result["matches"][1]["chain"], [
            {"path": "bin/run", "owner": CMD, "link_target": "../lib/run"},
            {"path": "lib/run", "owner": LIB, "link_target": "tool"},
            {"path": "lib/tool", "owner": LIB},
        ])

    def test_bad_links_never_complete_a_set(self):
        self.command["files"]["bin/run"] = {"link_target": "../lib/tool"}
        for target in ["../bin/run", "missing", "/bin/run", "../../bin/run", "libdemo.so"]:
            with self.subTest(target=target):
                self.library["files"]["lib/tool"] = {"link_target": target}
                result = ProductIndex([self.library, self.command]).coverage(JLL, [LIB, CMD])
                self.assertEqual(result["coverage"], "partial")
                self.assertEqual(result["missing"], ["run"])

    def test_pinned_harfbuzz_and_unresolved_mpi(self):
        data = json.loads(Path("sample/inputs.json").read_text())
        jlls = {j["name"]: j for j in data["jlls"]}
        digests = {item["build"]["name"]: item["build"]["sha256"] for item in data["builds"]}
        index = ProductIndex(data["builds"])
        selected = [digests["harfbuzz"], digests["libharfbuzz"]]
        result = index.coverage(jlls["HarfBuzz_jll"], selected)
        self.assertEqual(result["coverage"], "complete")
        self.assertEqual([m["owner"] for m in result["matches"]], [digests["libharfbuzz"]] * 3)
        self.assertEqual(index.coverage(jlls["HDF5_jll"], selected)["coverage"], "unknown")
