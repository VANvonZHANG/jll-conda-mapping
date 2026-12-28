import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch

from mapping.metadata import Listing, Unchecked
from mapping.metadata_cache import lookup


BUILD = {
    "url": "https://conda.anaconda.org/conda-forge/linux-64/demo-1-x_0.conda",
    "sha256": "a" * 64,
    "size": 8100,
}
LISTING = Listing({"lib/demo.so": "softlink"}, 3, 1030)


class MetadataCache(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cache = Path(directory.name)
        self.inspect = Mock(return_value=LISTING)

    def read(self, build=BUILD):
        return lookup(build, self.cache, inspect=self.inspect)

    def test_warm_cache_keeps_only_declarations_and_has_no_transfer(self):
        build = {**BUILD, "files": {"lib/demo.so": {"link_target": "unverified"}}}
        self.assertEqual(self.read(build), (LISTING, False))
        self.assertEqual(self.read(), (Listing(LISTING.paths, 0, 0), True))
        self.inspect.assert_called_once_with(build)
        path, = self.cache.rglob("*.json")
        saved = json.loads(path.read_bytes())
        self.assertEqual(saved.keys(), {"reader_version", "expected_build", "record_sha256", "paths"})
        self.assertNotIn("files", saved["expected_build"])
        self.assertEqual(saved["paths"], LISTING.paths)

    def test_change_of_identity_or_reader_requires_a_new_observation(self):
        self.read()
        for build in (dict(BUILD, sha256="b" * 64), dict(BUILD, size=8200),
                      dict(BUILD, url=BUILD["url"].replace("demo", "other"))):
            self.assertFalse(self.read(build).hit)
        self.assertFalse(self.read().hit)
        with patch("mapping.metadata_cache.READER_VERSION", 2):
            self.assertFalse(self.read().hit)
            self.assertTrue(self.read().hit)
        self.assertTrue(self.read().hit)

    def test_missing_listing_retries_but_empty_listing_is_reusable(self):
        self.inspect.side_effect = [Unchecked("unavailable", 1, 0), Listing({}, 3, 400)]
        self.assertIsInstance(self.read().result, Unchecked)
        self.assertFalse(list(self.cache.rglob("*.json")))
        self.assertFalse(self.read().hit)
        self.assertEqual(self.read(), (Listing({}, 0, 0), True))

    def test_damaged_or_modified_record_requires_a_fresh_read(self):
        self.read()
        path, = self.cache.rglob("*.json")
        original = path.read_bytes()
        for data in (b"{", b"null", original.replace(b"softlink", b"hardlink")):
            path.write_bytes(data)
            self.assertFalse(self.read().hit)
            self.assertEqual(path.read_bytes(), original)

    def test_interrupted_replacement_retains_previous_record(self):
        self.read()
        with patch("mapping.metadata_cache.os.replace", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                self.read(dict(BUILD, size=8200))
        self.assertTrue(self.read().hit)
        self.assertFalse(self.read(dict(BUILD, size=8200)).hit)

    def test_simultaneous_consumers_share_one_cold_read(self):
        barrier = Barrier(6)

        def concurrent_read(_):
            barrier.wait(timeout=10)
            return self.read()

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(concurrent_read, range(6)))
        self.assertEqual(sum(reading.hit for reading in results), 5)
        self.inspect.assert_called_once()
