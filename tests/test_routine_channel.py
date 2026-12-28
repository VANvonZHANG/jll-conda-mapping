import unittest

import test_live_channel
from mapping.live_channel import CHANNEL, CHANNEL_READER_VERSION, refresh_channel
from mapping.metadata import Listing, Unchecked
from mapping.metadata_cache import Reading


class RoutineChannel(unittest.TestCase):
    def setUp(self):
        self.source = test_live_channel.ChannelRefresh()
        self.source.setUp()
        self.previous = {"reader_version": CHANNEL_READER_VERSION, "builds": self.source.seeds}
        self.calls = []
        self.result = Listing({"bin/demo": "hardlink"}, 3, 567)

    def fetch(self, url):
        if url.endswith(".conda"):
            self.fail(f"Unexpected archive request for {url}")
        return self.source.fetch(url)

    def reader(self, build, cache):
        self.calls.append((build["url"], cache))
        return Reading(self.result, False)

    def refresh(self, previous, **options):
        return refresh_channel(self.source.seeds, previous, self.fetch, reader=self.reader, **options)

    def add(self, version):
        archive = self.source.archive.replace(b"demo-1", f"demo-{version}".encode())
        entry = test_live_channel.entry(version, archive)
        self.source.index.append(entry)
        self.source.release.append(entry)
        self.source.archives[entry["basename"]] = archive
        return entry

    def test_new_declarations_replay_without_payload_or_transfer_counters(self):
        new = self.add("2")
        channel = self.refresh(self.previous, cache="local")
        self.assertEqual(channel["builds"], self.source.seeds)
        url = CHANNEL + new["basename"]
        self.assertEqual(channel["declarations"], {new["sha256"]: {
            "build": {"name": "demo", "version": "2", "build": "x_0", "subdir": "linux-64",
                      "channel": "conda-forge", "url": url, "size": new["size"], "sha256": new["sha256"]},
            "paths": {"bin/demo": "hardlink"},
        }})
        self.assertEqual(self.refresh(channel), channel)
        self.assertEqual(self.calls, [(url, "local")])
        self.result = Listing({"bin/demo": "hardlink"}, 5, 890)
        self.assertEqual(self.refresh(channel, full=True, cache="local"), channel)
        self.assertEqual(self.calls[-1], (url, None))

    def test_failure_is_retryable_and_cannot_erase_or_contradict_success(self):
        new = self.add("2")
        failure = Unchecked("transient URL with private data", 1, 22)
        success = self.result
        self.result = failure
        channel = self.refresh(self.previous)
        self.assertEqual(channel["declarations"][new["sha256"]]["reason"], "Metadata unavailable")
        self.result = success
        restored = self.refresh(channel)
        self.assertEqual(restored["declarations"][new["sha256"]]["paths"], success.paths)
        self.result = failure
        self.assertEqual(self.refresh(restored, full=True), restored)
        self.result = Listing({}, 2, 123)
        with self.assertRaises(ValueError):
            self.refresh(restored, full=True)

    def test_verified_build_survives_new_declaration_until_withdrawn(self):
        old = self.add("2")
        channel = refresh_channel(self.source.seeds, self.previous, self.source.fetch, verify_archives=True)
        self.assertEqual(self.source.downloads, [old["basename"]])
        self.assertEqual(channel["declarations"], {})
        new = self.add("3")
        staged = self.refresh(channel)
        self.assertEqual(staged["builds"], channel["builds"])
        self.assertEqual(set(staged["declarations"]), {new["sha256"]})
        old["labels"] = ["broken"]
        self.assertEqual(self.refresh(staged)["builds"], self.source.seeds)

    def test_replacement_at_seed_url_cannot_reuse_verified_files(self):
        self.source.seed["sha256"] = "a" * 64
        staged = self.refresh(self.previous)
        self.assertEqual(staged["builds"], [])
        self.assertEqual(set(staged["declarations"]), {"a" * 64})
        self.source.seed["labels"] = ["broken"]
        self.assertEqual(self.refresh(staged)["declarations"], {})

    def test_only_one_verified_extra_survives_a_seed_change(self):
        self.add("2")
        previous = refresh_channel(self.source.seeds, self.previous, self.source.fetch, verify_archives=True)
        new = self.add("3")
        seeds = [{"build": {"url": CHANNEL + new["basename"], "name": "demo", "version": "3"}}]
        staged = refresh_channel(seeds, previous, self.fetch, reader=self.reader)
        self.assertEqual([row["build"]["version"] for row in staged["builds"]], ["2"])
        self.assertEqual(set(staged["declarations"]), {new["sha256"]})
