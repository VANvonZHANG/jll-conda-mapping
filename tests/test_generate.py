import json
import unittest
from pathlib import Path

from mapping.generate import generate


def snapshot():
    return json.loads(Path("sample/inputs.json").read_text())


def records(data):
    return {item["jll"]["name"]: item for item in generate(data)["records"]}


class Sample(unittest.TestCase):
    def test_byte_for_byte_replay(self):
        expected = Path("sample/candidates.json").read_bytes()
        actual = json.dumps(generate(snapshot()), indent=2, sort_keys=True) + "\n"
        self.assertEqual(actual.encode(), expected)

    def test_owner_instead_of_package_name(self):
        data = snapshot()
        harf = records(data)["HarfBuzz_jll"]
        provider, = harf["providers"]
        self.assertEqual(provider["build"]["name"], "libharfbuzz")
        self.assertEqual({m["path"] for m in provider["matches"]}, {
            "lib/libharfbuzz.so", "lib/libharfbuzz-gobject.so", "lib/libharfbuzz-subset.so",
        })
        data["builds"] = [b for b in data["builds"] if b["build"]["name"] == "harfbuzz"]
        self.assertEqual(len(data["builds"]), 1)
        miss = records(data)["HarfBuzz_jll"]
        self.assertEqual(miss["status"], "Unknown")
        self.assertEqual(miss["providers"], [])
        self.assertIn("No matching product", miss["reason"])

    def test_file_coverage_does_not_qualify_either_build(self):
        result = records(snapshot())["Zstd_jll"]
        self.assertEqual(result["jll"]["version"], "1.5.7+2")
        self.assertEqual(result["status"], "Candidate")
        self.assertEqual({p["build"]["build"] for p in result["providers"]},
                         {"hb78ec9c_7", "h5c3369b_0"})
        for p in result["providers"]:
            self.assertEqual(p["coverage"], "complete")
            self.assertEqual({m["product"] for m in p["matches"]}, {"libzstd", "zstd", "zstdmt"})

    def test_versions_and_soname(self):
        result = records(snapshot())["Bzip2_jll"]
        self.assertEqual(result["jll"]["version"], "1.0.10")
        self.assertEqual(result["jll"]["upstream_version"], "1.0.8")
        match, = result["providers"][0]["matches"]
        self.assertEqual(match["via"], "soname")
        self.assertEqual(match["path"], "lib/libbz2.so.1.0")
        self.assertEqual(match["link_target"], "libbz2.so.1.0.8")

    def test_unresolved_variant_and_other_libraries(self):
        result = records(snapshot())
        self.assertEqual(result["HDF5_jll"]["status"], "Unknown")
        self.assertIn("mpi", result["HDF5_jll"]["reason"])
        iconv, = result["Libiconv_jll"]["providers"]
        self.assertEqual({m["product"] for m in iconv["matches"]}, {"libiconv", "libcharset"})
        self.assertEqual(result["Libuuid_jll"]["providers"][0]["build"]["name"], "libuuid")


class ProductMatching(unittest.TestCase):
    def setUp(self):
        self.data = snapshot()
        jll = next(j for j in self.data["jlls"] if j["name"] == "Zstd_jll")
        self.data["jlls"] = [dict(jll, name="Unrelated_jll", products=[
            {"kind": "file", "name": "data", "path": "share/a"},
            {"kind": "executable", "name": "run", "path": "bin/b"},
        ])]
        self.data["builds"] = [b for b in self.data["builds"] if b["build"]["name"] == "zstd"]
        self.left, self.right = self.data["builds"]
        self.left["files"] = {"share/a": {"executable": False}}
        self.right["files"] = {"bin/b": {"executable": True}}

    def test_alternatives_cannot_pool_products(self):
        result = records(self.data)["Unrelated_jll"]
        self.assertEqual(result["status"], "Candidate")
        self.assertCountEqual([(p["coverage"], p["missing"]) for p in result["providers"]],
                              [("partial", ["run"]), ("partial", ["data"])])
        self.data["builds"].reverse()
        self.assertEqual(records(self.data)["Unrelated_jll"], result)

    def test_invalid_links_and_modes_cannot_supply_command(self):
        for target in ["b", "missing", "../../bin/b", "/bin/b", "../share/a"]:
            with self.subTest(target=target):
                self.right["files"] = {
                    "bin/b": {"link_target": target}, "share/a": {"executable": False},
                }
                result = records(self.data)["Unrelated_jll"]
                self.assertEqual([p["missing"] for p in result["providers"]], [["run"], ["run"]])

    def test_duplicate_identity_cannot_replace_an_inventory(self):
        self.data["builds"].append(self.left)
        with self.assertRaisesRegex(ValueError, "Duplicate build"):
            generate(self.data)
