import json
import unittest
from pathlib import Path

from mapping.project_locks import locked_build
from mapping.selection import candidate, recent, select


def lock(filename, digest, base="conda.anaconda.org/conda-forge/linux-64"):
    return locked_build(f"https://{base}/{filename}", {"sha256": digest, "size": 100})


class Selection(unittest.TestCase):
    def test_conda_order_includes_prereleases_and_all_equivalent_spellings(self):
        versions = {
            "number": ["1.9", "1.10"], "final": ["1.0rc1", "1.0"],
            "preview": ["2.0rc1", "1.9"], "epoch": ["1!1", "10"],
            "ties": ["1.0", "1.0.0", "0.9", "1..1"], "unknown": ["1!!"],
        }
        selected, unranked = recent(versions)
        self.assertEqual(selected, {("number", "1.10"), ("final", "1.0"),
                                    ("preview", "2.0rc1"), ("epoch", "1!1"),
                                    ("ties", "1.0"), ("ties", "1.0.0")})
        self.assertEqual(unranked, [("ties", "1..1"), ("unknown", "1!!")])

    def test_rank_entire_committed_census(self):
        releases = json.loads(Path("census/linux-64/releases.json").read_bytes())
        selected, unranked = recent(releases)
        self.assertEqual(unranked, [])
        self.assertEqual({name for name, _ in selected}, releases.keys())
        self.assertEqual(recent({"tmux": ["3.7_", "3.7b_", "3.7c_", "3.8_", "3.8a_"]})[0],
                         {("tmux", "3.8a_")})

    def test_all_builds_prefer_modern_and_preserve_exact_legacy_and_older_locks(self):
        releases = {"pkg": {"1": [1, 0, 0], "2": [1, 1, 2]}}
        records = {
            "pkg-1-a.conda": ["a" * 64, 100, None],
            "pkg-2-b.conda": ["b" * 64, 150, 1234567890000],
            "pkg-2-b.tar.bz2": ["c" * 64, 100, None],
            "pkg-2-c.conda": ["d" * 64, 20, None],
            "pkg-2-c.tar.bz2": ["e" * 64, 50, None],
            "pkg-2-d.conda": ["f" * 64, 30, None],
            "pkg-2-e.tar.bz2": ["0" * 64, 40, None],
        }
        locks = {d * 64: lock(f, d * 64) for d, f in [("a", "pkg-1-a.conda"), ("c", "pkg-2-b.tar.bz2")]}
        report, builds = select(releases, records, locks)
        self.assertEqual((report, builds), select(releases, dict(reversed(records.items())), locks))
        self.assertEqual(set(builds), {d * 64 for d in "abcdf0"})
        self.assertEqual(report["counts"]["recent_variants"], 4)
        self.assertEqual(report["counts"]["selected_variants"], 5)
        self.assertEqual(report["counts"]["selected_archives"], 6)
        self.assertEqual(report["counts"]["ready_bytes"], 440)
        self.assertEqual(builds["a" * 64], {**locks["a" * 64], "timestamp": None, "recent": False, "locked": True})
        self.assertEqual(builds["b" * 64]["timestamp"], 1234567890000)
        self.assertFalse(builds["b" * 64]["locked"])
        self.assertTrue(builds["c" * 64]["locked"])

    def test_locks_never_substitute_changed_or_missing_archives(self):
        statuses = ["removed", "revoked", "absent", "incomplete", "changed_sha256", "changed_size"]
        records = {f"pkg-1-{i}.conda": r for i, r in enumerate(
            [*statuses[:3], [None, 100, None], ["b" * 64, 100, None], ["5" * 64, 17, None]])}
        locks = {str(i) * 64: lock(f, str(i) * 64) for i, f in enumerate(records)}
        locks["6" * 64] = lock("pkg-1-6.conda", "6" * 64, "conda.anaconda.org/conda-forge/noarch")
        locks["7" * 64] = lock("pkg-1-7.conda", "7" * 64, "prefix.dev/julia-forge/linux-64")
        records["pkg-2-x.conda"] = ["e" * 64, 100, None]
        report, builds = select({"pkg": {"1": [3, 0, 0], "2": [1, 0, 0]}}, records, locks)
        self.assertEqual(list(builds), ["e" * 64])
        for i, status in enumerate([*statuses, "noarch", "other_channel"]):
            self.assertEqual(report["locks"][str(i) * 64], {"filename": f"pkg-1-{i}.conda", "status": status})

    def test_skip_incomplete_and_unsupported_but_reject_malformed_fields(self):
        records = {"pkg-1-a.conda": ["a" * 64, None, 0], "pkg-1-a.tar.bz2": ["b" * 64, 10, None],
                   "pkg-1-*.conda": ["c" * 64, 10, None], "pkg-1-b.conda": [None, 1, None]}
        report, builds = select({"pkg": {"1": [2, 0, 1]}}, records, {})
        self.assertFalse(builds)
        self.assertEqual(report["counts"]["skipped"], {"incomplete": 2, "unsupported_transport": 1})
        for row in [[], [True, None, None], ["a", 1, 1], [None, 0, None], [None, True, None],
                    [None, 1, -1], [None, 1, False], [None, 1, "1"], "bogus"]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                candidate("pkg-1-a.conda", row)

    def test_reject_extra_missing_or_misgrouped_rows_and_conflicting_digests(self):
        row = ["a" * 64, 100, None]
        other = ["b" * 64, 100, None]
        releases = {"pkg": {"1": [1, 0, 0], "2": [1, 0, 0]}, "foo": {"1": [0, 1, 0]}}
        records = {"pkg-2-a.conda": row, "foo-1-b.tar.bz2": other}
        for rows in [{}, {**records, "pkg-1-a.conda": other}, {**records, "pkg-1-a.conda": "absent"},
                     {"pkg-2-a.tar.bz2": row, "foo-1-b.conda": other}, {**records, "pkg-2-a.conda": other}]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                select(releases, rows, {})
        with self.assertRaises(ValueError):
            select(releases, records, {"c" * 64: lock("pkg-1-a.conda", "c" * 64)})
