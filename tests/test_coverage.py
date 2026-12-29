import unittest
from pathlib import Path

from mapping import coverage, delta
from mapping.selection import candidate


A, B, C = (letter * 64 for letter in "abc")
LIB = {"name": "lib", "kind": "library", "path": "lib/x.so", "soname": "x.so.2"}
TOOL = {"name": "tool", "kind": "executable", "path": "bin/tool"}
SCANS = {"general_commit": "f" * 40, "scans": {
    uuid: {"jll": {"name": "Demo_jll", "source_tree": "1" * 40, "products": products}}
    for uuid, products in [("both", [LIB, TOOL]), ("library", [LIB]), ("empty", [])]
}}


def build(sha, name):
    return candidate(f"{name}-1-{sha[:4]}.conda", [sha, 1234, 1])


class Coverage(unittest.TestCase):
    def test_split_packages_and_conflicting_variants_only_cover_the_union(self):
        for name in ("tools", "demo"):
            with self.subTest(name=name):
                pins = {A: build(A, "demo"), B: build(B, name)}
                rows = {A: {"paths": {"lib/x.so": "softlink", "lib/x.so.2": "hardlink"}},
                        B: {"paths": {"bin/tool": "hardlink"}}}
                result = coverage.declarations(pins, rows, SCANS)
                self.assertEqual(result["matched_products"], 3)
                self.assertEqual(result["any_hit"], 2)
                self.assertEqual(result["all_declared"], 2)
                self.assertEqual(result["all_in_one_build"], 1)
                self.assertEqual(result["no_products"], 1)
                self.assertEqual(result["ambiguous_products"], 0)
                self.assertEqual(result["rows"]["both"]["single_build_owners"], [])
                self.assertEqual(result["rows"]["library"]["single_build_owners"], [A])
                self.assertEqual(result["approval"], "unchecked")

    def test_owners_across_aliases_and_unchecked_archives(self):
        pins = {A: build(A, "demo"), B: build(B, "other"), C: build(C, "tools")}
        rows = {A: {"paths": {"lib/x.so": "softlink"}}, B: {"paths": {"lib/x.so.2": "hardlink"}},
                C: {"reason": "HTTP 429"}}
        result = coverage.declarations(pins, rows, SCANS)
        self.assertEqual(result["ambiguous_jlls"], 2)
        self.assertEqual(result["ambiguous_products"], 2)
        self.assertEqual(result["partial"], 1)
        self.assertEqual(result["rows"]["both"]["owners"], {"lib": [A, B]})
        self.assertEqual(result["rows"]["both"]["missing"], ["tool"])
        self.assertEqual(result["unchecked"], {C: "HTTP 429"})
        self.assertEqual(result["unchecked_builds"], 1)

    def test_withdrawn_declarations_disappear_from_incremental_coverage(self):
        pins = {A: build(A, "demo"), B: build(B, "tools")}
        rows = {A: {"paths": {"lib/x.so": "hardlink"}}, B: {"paths": {"bin/tool": "hardlink"}}}
        old, _ = delta.refresh(pins, rows)
        new, _ = delta.refresh({B: pins[B]}, {}, previous=old, retired={"demo-1-aaaa.conda": "revoked"})
        result = coverage.declarations(*delta.replay(new), SCANS)
        self.assertEqual(result, coverage.declarations({B: pins[B]}, {B: rows[B]}, SCANS))
        self.assertEqual(result["candidate_owners"], [B])
        self.assertEqual(result["no_hit"], 1)
        self.assertEqual(result["rows"]["both"]["missing"], ["lib"])

    def test_replay_frozen_pilot_and_priority_once_per_archive(self):
        result = coverage.report([Path("priority"), Path("manifests"), Path("priority")])
        self.assertEqual(result["batch"]["listings"], 48)
        self.assertEqual(result["general"]["unchecked_builds"], 16)
        self.assertEqual(result["general"]["any_hit"], 30)
        self.assertEqual(result["general"]["matched_products"], 92)
        self.assertEqual(result["projects"]["locks"], 5)
        self.assertEqual(result["projects"]["environments"], 6)
        self.assertEqual(result["projects"]["verified_inventory"]["external_jlls"], 482)
        self.assertEqual(result["projects"]["declarations"]["shared"], 162)

    def test_all_priority_pages_count_distinct_products(self):
        result = coverage.report(coverage.DEFAULT_BATCHES)
        general = result["general"]
        self.assertEqual((general["matched_products"], general["any_hit"]), (94, 32))
        self.assertEqual((general["all_declared"], general["all_in_one_build"], general["partial"]), (25, 25, 7))
        self.assertEqual((general["ambiguous_products"], general["ambiguous_jlls"]), (60, 19))
        self.assertEqual((general["no_products"], general["no_hit"]), (987, 940))

    def test_historical_batch_cannot_enter_the_current_selection(self):
        with self.assertRaises(ValueError):
            coverage.report([Path("history")])
