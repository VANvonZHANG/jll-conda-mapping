import copy
import json
import unittest

from mapping import history
from mapping.selection import candidate


def row(n):
    return [f"{n:064x}", 100, None]


class History(unittest.TestCase):
    def setUp(self):
        self.releases = {
            "a": {"1": [1, 1, 0], "2": [1, 0, 0]},
            "b": {"0": [1, 0, 1], "1": [1, 0, 0]},
            "c": {"1": [0, 0, 1], "1!!": [1, 0, 0], "2": [1, 0, 0]},
        }
        self.archives = {filename: row(i) for i, filename in enumerate([
            "a-2-x.conda", "b-1-x.conda", "c-2-x.conda", "b-0-y.tar.bz2",
            "a-1-x.conda", "a-1-y.tar.bz2", "b-0-y.conda", "b-0-z.conda",
            "c-1-x.conda", "c-1-x.tar.bz2", "c-1!!-x.conda",
        ])}
        self.current = {r[0]: candidate(f, r) for f, r in list(self.archives.items())[:4]}
        self.archives.update({"b-0-a.conda": "removed", "b-0-b.conda": "revoked", "a-0-a.conda": "removed"})

    def select(self, **options):
        evidence, builds = history.select(self.releases, self.archives, self.current, {}, **options)
        self.assertEqual(history.replay(self.releases, self.current, {}, json.loads(json.dumps(evidence))), builds)
        return evidence, builds

    def test_priority_and_withdrawals(self):
        options = {"requested": [("b", "0")], "providers": ["c"], "limit": 3}
        evidence, builds = self.select(**options)
        self.assertEqual(evidence["reasons"], {
            "b-0-z.conda": "requested", "c-1-x.conda": "uncovered", "a-1-x.conda": "other",
        })
        self.assertEqual(evidence["withdrawn"], {
            "b-0-a.conda": "removed", "b-0-b.conda": "revoked", "a-0-a.conda": "removed",
        })
        self.assertEqual(evidence["counts"], {
            "historical": 5, "eligible": 4, "selected": 3, "remaining": 2, "excluded": 1,
        })
        self.assertFalse(self.current.keys() & builds.keys())
        self.archives = dict(reversed(self.archives.items()))
        self.assertEqual(self.select(**options), (evidence, builds))

    def test_dual_variants_and_old_locks_count_once_across_batches(self):
        first, builds = self.select(requested=[("a", "1")], limit=2)
        self.assertEqual(set(first["records"]), {"a-1-x.conda", "a-1-y.tar.bz2"})
        self.current.update(builds)
        second, more = self.select()
        self.assertEqual(set(second["records"]), {"b-0-z.conda", "c-1-x.conda"})
        self.current.update(more)
        last, empty = self.select()
        self.assertEqual(last["counts"]["remaining"], 1)
        self.assertEqual(empty, {})

    def test_incomplete_and_untransportable_do_not_consume_slots(self):
        self.archives["a-1-*.conda"] = self.archives.pop("a-1-x.conda")
        self.archives["a-1-y.tar.bz2"] = [None, 100, None]
        evidence, _ = self.select()
        self.assertEqual(set(evidence["blocked"]), {"a-1-*.conda", "a-1-y.tar.bz2"})
        self.assertEqual(evidence["counts"]["excluded"], 3)
        self.assertEqual(evidence["counts"]["selected"], 2)

    def test_inconsistent_evidence_and_duplicate_digests_fail_replay(self):
        data, _ = self.select()
        for section, key, value in (
            ("counts", "remaining", 0), ("records", "a-1-x.conda", row(0)),
            ("records", "c-1-x.conda", row(7)), ("withdrawn", "b-0-b.conda", "absent"),
            ("records", "a-2-x.conda", row(99)), ("reasons", "a-1-x.conda", "requested"),
        ):
            damaged = copy.deepcopy(data)
            damaged[section][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                history.replay(self.releases, self.current, {}, damaged)
        data["records"].pop("c-1-x.conda")
        with self.assertRaises(ValueError):
            history.replay(self.releases, self.current, {}, data)

    def test_cap_and_missing_current_variant(self):
        for value in (0, 9, True):
            with self.assertRaises(ValueError):
                self.select(limit=value)
        self.current.pop(row(0)[0])
        with self.assertRaises(ValueError):
            self.select()

    def test_collection_rejects_changed_source_and_partial_history(self):
        self.archives["a-2-x.conda"] = row(99)
        with self.assertRaises(ValueError):
            self.select()
        self.archives["a-2-x.conda"] = row(0)
        del self.archives["a-1-y.tar.bz2"]
        with self.assertRaises(ValueError):
            self.select(limit=1)

    def test_current_exclusions_stay_outside_history(self):
        self.current.pop(row(0)[0])
        self.archives["a-2-*.conda"] = self.archives.pop("a-2-x.conda")
        skipped = {"a-2-*.conda": "unsupported_transport"}
        evidence, selected = history.select(self.releases, self.archives, self.current, skipped)
        self.assertEqual(evidence["counts"]["historical"], 5)
        self.assertEqual(evidence["blocked"], {})
        self.assertEqual(history.replay(self.releases, self.current, skipped, evidence), selected)
