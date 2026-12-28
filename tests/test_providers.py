import unittest

from mapping.project_locks import locked_build
from mapping.providers import ProviderIndex, general_report, locked_rows, project_report
from mapping.refresh import read_json

A, B, C, D = (letter * 64 for letter in "abcd")
JLL = {"name": "Demo_jll", "source_tree": "0" * 40, "products": [
    {"name": "lib", "kind": "library", "path": "lib/x.so", "soname": "x.so.2"},
    {"name": "tool", "kind": "executable", "path": "bin/tool"},
]}


def build(sha, name, files=None):
    url = f"https://conda.anaconda.org/conda-forge/linux-64/{name}-1.0-{sha[:4]}.conda"
    return {**locked_build(url, {"sha256": sha, "size": 1234}), "files": files or {}}


class Providers(unittest.TestCase):
    def test_alternate_builds_and_unchecked_inputs_stay_distinct(self):
        builds = {B: build(B, "demo"), A: build(A, "demo"), C: build(C, "helper"), D: build(D, "tool")}
        rows = {B: {"paths": {"lib/x.so": "hardlink", "bin/tool": "hardlink"}},
                A: {"paths": {"lib/x.so": "softlink", "lib/x.so.2": "hardlink"}},
                C: {"reason": "HTTP 403"}}
        index = ProviderIndex(builds, rows)
        self.assertEqual(index.unchecked, {C: "HTTP 403", D: "Queued"})
        hits = index.matches(JLL)
        self.assertEqual([(m["product"], m["via"], m["owner"], m["ambiguous"]) for m in hits], [
            ("lib", "path", A, True), ("lib", "path", B, True),
            ("lib", "soname", A, False), ("tool", "path", B, False),
        ])
        self.assertTrue(all(m["link_target"] is None and m["executable"] is None for m in hits))
        self.assertEqual(hits, ProviderIndex(dict(reversed(builds.items())), rows).matches(JLL))
        with self.assertRaises(ValueError):
            locked_rows(builds, rows, [A, B], [JLL])
        self.assertEqual(locked_rows(builds, rows, [B], [JLL])["unchecked"], {})
        self.assertEqual(locked_rows(builds, rows, [B], [JLL])["rows"][0]["verified"]["coverage"], "none")

    def test_chain_follows_only_locked_verified_targets_and_modes(self):
        builds = {
            A: build(A, "links", {"lib/x.so": {"link_target": "real"}, "bin/tool": {"executable": False}}),
            B: build(B, "data", {"lib/real": {"executable": False}}),
            C: build(C, "other", {"lib/real": {"executable": False}}),
        }
        declarations = {A: {"paths": {"lib/x.so": "softlink", "bin/tool": "hardlink"}},
                        B: {"paths": {"lib/real": "hardlink"}}}
        for digests in ([A], [A, B, C]):
            row = locked_rows(builds, declarations, digests, [JLL])["rows"][0]
            self.assertEqual(len(row["declared"]), 2)
            self.assertEqual(row["verified"]["coverage"], "none")
        result = locked_rows(builds, declarations, [A, B], [JLL])["rows"][0]["verified"]
        self.assertEqual(result["missing"], ["tool"])
        self.assertEqual([hop["owner"] for hop in result["matches"][0]["chain"]], [A, B])

    def test_declared_paths_cannot_escape_the_selection(self):
        for builds, declarations in [
            ({}, {A: {"paths": {}}}),
            ({A: build(B, "demo")}, {}),
            ({A: build(A, "demo")}, {A: {"paths": {"../bin/tool": "hardlink"}}}),
        ]:
            with self.assertRaises(ValueError):
                ProviderIndex(builds, declarations)

    def test_general_matches_by_product_and_deduplicates_aliases(self):
        builds = {A: build(A, "demo"), B: build(B, "zstd")}
        rows = {A: {"paths": {"lib/libzstd.so": "softlink", "lib/libzstd.so.1": "hardlink"}},
                B: {"paths": {"bin/zstd": "directory"}}}
        report = general_report(builds, rows)
        self.assertEqual(report["candidate_owners"], [A])
        zstd = next(row for row in report["rows"].values() if row["name"] == "Zstd_jll")
        self.assertEqual([m["via"] for m in zstd["declared"]], ["path", "soname"])
        self.assertEqual(report["matched_products"], 1)
        self.assertEqual(report["approval"], "unchecked")

    def test_wflow_harfbuzz_and_project_comparisons(self):
        report = project_report()
        self.assertEqual(report["baseline"]["external_jlls"], 482)
        self.assertEqual(report["comparison"]["shared"], 162)
        self.assertEqual(report["comparison"]["declared_only"], 121)
        self.assertEqual(report["comparison"]["verified_only"], 0)
        env = report["projects"]["Deltares/Wflow.jl"]["default"]
        row = next(r for r in env["rows"] if r["name"] == "HarfBuzz_jll")
        builds = read_json("projects/inputs.json")["builds"]
        for matches in [row["declared"], row["verified"]["matches"]]:
            self.assertEqual({m["product"] for m in matches},
                             {"libharfbuzz", "libharfbuzz_subset", "libharfbuzz_gobject"})
            self.assertEqual({builds[m["owner"]]["name"] for m in matches}, {"libharfbuzz"})
