import unittest

from mapping.delta import refresh, replay
from mapping.metadata_cache import READER_VERSION
from mapping.project_locks import locked_build

A, B, C = (letter * 64 for letter in "abc")
LISTING = {"paths": {"lib/libx.so": "softlink"}}
EMPTY = {"paths": {}}
ERROR = {"reason": "HTTP 429"}


def build(sha, name="libx", size=120):
    url = f"https://conda.anaconda.org/conda-forge/linux-64/{name}-1-0.conda"
    return locked_build(url, {"sha256": sha, "size": size})


class Delta(unittest.TestCase):
    def setUp(self):
        self.builds = {A: build(A), B: build(B, "liby")}
        self.files, _ = refresh(self.builds, {A: LISTING, B: EMPTY})

    def test_fresh_and_incremental_converge_after_addition_and_replacement(self):
        current = {A: build(A), C: build(C, "liby"), "d" * 64: build("d" * 64, "libz")}
        incremental, changes = refresh(current, {C: ERROR}, previous=self.files)
        fresh, _ = refresh(current, {A: LISTING, C: ERROR})
        self.assertEqual(incremental, fresh)
        self.assertEqual(replay(incremental), (current, {A: LISTING, C: ERROR}))
        self.assertEqual(changes["filenames"], {"libx-1-0.conda": "unchanged",
                                               "liby-1-0.conda": "replaced", "libz-1-0.conda": "added"})
        self.assertEqual((changes["reused"], changes["queued"]), (1, 1))

    def test_unchanged_reuses_empty_listings_and_never_reuses_failures(self):
        again, changes = refresh(dict(reversed(self.builds.items())), {}, previous=self.files)
        self.assertEqual(again, self.files)
        self.assertEqual(changes["reused"], 2)
        failed, _ = refresh(self.builds, {A: ERROR}, previous=again)
        self.assertEqual(replay(failed)[1], {A: ERROR, B: EMPTY})
        retry, changes = refresh(self.builds, {}, previous=failed)
        self.assertEqual(replay(retry)[1], {B: EMPTY})
        self.assertEqual(changes["queued"], 1)

    def test_withdrawn_or_unselected_pins_lose_all_owners_until_reread(self):
        for evidence, status in (("removed", "removed"), ("revoked", "revoked"), ("absent", "absent"),
                                 (None, "unselected"), ([A, 120, None], "unselected"),
                                 ([B, 120, None], "replaced"), ([None, 120, None], "incomplete")):
            with self.subTest(evidence=evidence):
                retired = {"libx-1-0.conda": evidence} if evidence else {}
                empty, changes = refresh({}, {}, previous=self.files, retired=retired)
                self.assertEqual(changes["filenames"]["libx-1-0.conda"], status)
                self.assertEqual(replay(empty), ({}, {}))
                restored, _ = refresh(self.builds, {}, previous=empty)
                self.assertEqual(replay(restored), (self.builds, {}))
                observed, _ = refresh(self.builds, {A: LISTING, B: EMPTY}, previous=restored)
                self.assertEqual(observed, self.files)

    def test_reader_change_discards_owners(self):
        version = READER_VERSION + 1
        files, changes = refresh(self.builds, {}, previous=self.files, reader_version=version)
        self.assertTrue(changes["reader_changed"])
        with self.assertRaises(ValueError):
            replay(files)
        self.assertEqual(replay(files, reader_version=version), (self.builds, {}))

    def test_current_index_blocks_reuse_of_a_withdrawn_pin(self):
        for record in ("revoked", "removed", [C, 120, None]):
            with self.assertRaises(ValueError):
                refresh(self.builds, {}, previous=self.files, retired={"libx-1-0.conda": record})

    def test_changed_url_or_size_invalidates_same_sha(self):
        for pin in (build(A, "libz"), build(A, size=300)):
            files, _ = refresh({A: pin}, {}, previous=self.files)
            self.assertEqual(replay(files), ({A: pin}, {}))

    def test_corrupt_incomplete_and_extra_shards_fail_before_reuse(self):
        cases = [{**self.files, "other.json": b"{}"}]
        for name, data in self.files.items():
            incomplete = self.files.copy()
            del incomplete[name]
            cases.extend([incomplete, {**self.files, name: data + b" "}])
        for files in cases:
            with self.assertRaises(ValueError):
                replay(files)
            with self.assertRaises(ValueError):
                refresh(self.builds, {}, previous=files)

    def test_invalid_or_contradictory_observations_fail(self):
        for builds, observations in (({A: build(B)}, {}), ({A: build(A), B: build(B)}, {}),
                                     ({}, {A: LISTING}), (self.builds, {A: EMPTY}),
                                     (self.builds, {A: {"paths": {"../bad": "hardlink"}}}),
                                     (self.builds, {A: {"reason": "private error text"}})):
            with self.assertRaises(ValueError):
                refresh(builds, observations, previous=self.files)

    def test_changed_identity_keeps_new_evidence_even_with_same_paths(self):
        from mapping.discovery_refresh import revision
        for pin in (build(A, "other"), build(A, size=800)):
            selection = {"counts": {"ready_archives": 1}}
            files, changes = revision(selection, {A: pin}, {A: LISTING}, self.files)
            self.assertEqual(changes["reused"], 0)
            self.assertIn("coverage.json", files)

    def test_frozen_products_survive_an_unrelated_general_update(self):
        import tempfile
        from pathlib import Path
        from mapping.discovery_refresh import pinned_products, product_snapshot
        from mapping.publish import encode
        from mapping.select_builds import digest
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        old = {"general_commit": "1" * 40, "scans": {}}
        blob = product_snapshot(old)
        (root / "products.json").write_bytes(blob)
        (root / "coverage.json").write_bytes(encode({"products_sha256": digest(blob),
                                                    "general": {"general_commit": old["general_commit"]}}))
        self.assertEqual(pinned_products(root), old)
        (root / "products.json").write_bytes(b"{}")
        with self.assertRaises(ValueError):
            pinned_products(root)
