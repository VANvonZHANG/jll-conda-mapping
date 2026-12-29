import json
import unittest

from mapping import survey
from mapping.providers import ProviderIndex
from mapping.selection import candidate

A, B, C, D = (key * 64 for key in "abcd")
LIB = {"name": "lib", "kind": "library", "path": "lib/x.so", "soname": "x.so.2"}
TOOL = {"name": "tool", "kind": "executable", "path": "bin/tool"}
GROUP = {"artifacts": {"x86_64-linux-gnu": "a" * 40}, "products": [LIB, TOOL]}
TARGET = {"name": "Demo_jll", "groups": [GROUP], "source_tree": "f" * 40}


def build(sha, name):
    return {**candidate(f"{name}-1-{sha[:4]}.conda", [sha, 123, 1]), "recent": True}


def classify(pins, paths, target=TARGET):
    index = ProviderIndex(pins, {sha: {"paths": row} for sha, row in paths.items()})
    return survey.classify(target, index, pins, {A})


class Survey(unittest.TestCase):
    def test_same_name_partial_stops_before_alternate_even_if_more_paths_exist(self):
        pins = {A: build(A, "demo"), B: build(B, "other")}
        result = classify(pins, {A: {"lib/x.so.2": "hardlink"},
                                 B: {"lib/x.so": "hardlink", "bin/tool": "hardlink"}})
        self.assertEqual(result["stage"], "same")
        self.assertEqual(result["providers"], ["demo"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["missing"], ["tool"])
        self.assertEqual(result["builds"][A]["matched"]["lib"]["via"], "soname")

    def test_split_requires_distinct_packages_and_prefers_direct_paths(self):
        rows = {A: {}, B: {"lib/x.so": "softlink", "lib/x.so.2": "hardlink"}, C: {"bin/tool": "hardlink"}}
        pins = {A: build(A, "demo"), B: build(B, "other"), C: build(C, "other")}
        self.assertEqual(classify(pins, rows)["status"], "partial")
        pins[C] = build(C, "tools")
        result = classify(pins, rows)
        self.assertEqual(result["stage"], "alternate")
        self.assertEqual(result["status"], "split")
        self.assertEqual(result["missing"], [])
        self.assertEqual(result["builds"][B]["matched"]["lib"],
                         {"path": "lib/x.so", "path_type": "softlink", "via": "path"})

    def test_split_search_backtracks_when_one_name_blocks_a_later_product(self):
        builds = {A: build(A, "x"), B: build(B, "y"), C: build(C, "x"), D: build(D, "x")}
        hits = {A: {"a": {}}, B: {"a": {}}, C: {"b": {}}, D: {"b": {}}}
        self.assertEqual(survey.split_cover({"a", "b"}, hits, builds), [B, C])

    def test_partial_variants_cannot_combine_into_a_single_match(self):
        other = {"artifacts": {"x86_64-linux-gnu-cxx11": "b" * 40},
                 "products": [{**LIB, "path": "lib/y.so", "soname": "y.so"}, {**TOOL, "path": "bin/y"}]}
        result = classify({A: build(A, "demo")}, {A: {"lib/x.so": "hardlink", "bin/y": "hardlink"}},
                          {**TARGET, "groups": [GROUP, other]})
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(result["missing"]), 1)

    def test_rejects_out_of_scope_paths_builds_and_variant_replacement(self):
        pin = build(A, "demo")
        row = {"stage": "same", "entries": 1, "paths": {"bin/unrelated": "hardlink"}}
        with self.assertRaisesRegex(ValueError, "projection"):
            survey.projections({A: pin}, {A: row}, {"bin/tool"})
        with self.assertRaisesRegex(ValueError, "recent"):
            survey.projections({A: {**pin, "recent": False}}, {A: row}, set())
        frozen = {"scans": {"id": {"jll": {**TARGET, "products": [LIB]}}}}
        with self.assertRaisesRegex(ValueError, "replaced"):
            survey.query_paths({"id": TARGET}, frozen, {"demo"})

    def test_frozen_views_and_exclusion(self):
        files = survey.replay()
        for name, data in files.items():
            self.assertEqual((survey.ROOT / name).read_bytes(), data)
        results = json.loads(files["results.json"])
        names = json.loads(files["conda-forge.json"])
        self.assertEqual((len(results), len(names)), (642, 516))
        self.assertEqual(names["HarfBuzz_jll"], ["libharfbuzz"])
        self.assertEqual(results["brotli_jll"]["status"], "split")
        self.assertNotIn("louvain_jll", names)
        self.assertTrue(results["louvain_jll"]["excluded"])
        self.assertEqual(json.loads(files["coverage.json"])["outcomes"], {
            "same": {"single": 382, "partial": 57},
            "alternate": {"single": 45, "split": 13, "partial": 19},
            "unmatched": {"legacy_only": 46, "no_artifact": 3, "no_hit": 65, "no_products": 12},
        })

    def test_outside_search_is_disjoint_and_unreviewed(self):
        report = survey.replay(explore=True)
        self.assertEqual(report["evidence"], "unreviewed_paths_outside_survey")
        self.assertEqual((report["any_hit"], report["all_in_one_build"]), (88, 71))
        self.assertEqual(report["jlls"] - report["no_products"], 624)
        targets = json.loads((survey.ROOT / "targets.json").read_bytes())
        self.assertTrue(report["rows"].keys().isdisjoint(targets))
