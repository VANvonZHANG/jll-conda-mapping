import hashlib
import json
import unittest

from mapping.live_channel import CHANNEL_READER_VERSION, refresh_channel
from test_readers import demo_archive


def entry(version, archive):
    return {
        "basename": f"linux-64/demo-{version}-x_0.conda", "version": version,
        "sha256": hashlib.sha256(archive).hexdigest(), "size": len(archive),
        "labels": ["main"], "upload_time": f"2026-01-0{version}T00:00:00Z",
        "attrs": {"subdir": "linux-64", "build": "x_0", "depends": ["libfoo"]},
    }


def refresh_builds(seeds, previous, fetch, *, full=False):
    channel = {"reader_version": CHANNEL_READER_VERSION, "builds": previous}
    return refresh_channel(seeds, channel, fetch, full=full, verify_archives=True)["builds"]


class ChannelRefresh(unittest.TestCase):
    def setUp(self):
        self.archive = demo_archive()
        self.seed = entry("1", self.archive)
        self.index = [self.seed]
        self.release = [self.seed]
        self.archives = {self.seed["basename"]: self.archive}
        self.downloads = []
        self.seeds = refresh_builds([{
            "build": {"name": "demo", "version": "1", "url":
                      "https://conda.anaconda.org/conda-forge/linux-64/demo-1-x_0.conda"}
        }], [], self.fetch)
        self.downloads.clear()

    def fetch(self, url):
        if url == "https://api.anaconda.org/package/conda-forge/demo":
            return json.dumps({"name": "demo", "files": self.index})
        if url.startswith("https://api.anaconda.org/release/conda-forge/demo/"):
            return json.dumps({"distributions": self.release})
        path = url.removeprefix("https://conda.anaconda.org/conda-forge/")
        self.downloads.append(path)
        return self.archives[path]

    def test_select_latest_upload_within_budget_and_replay(self):
        for version in ("4", "3", "2"):
            archive = self.archive.replace(b"demo-1", f"demo-{version}".encode())
            record = entry(version, archive)
            self.archives[record["basename"]] = archive
            self.index.append(record)
            self.release.append(record)
        self.index[1]["size"] = 8_000_001
        self.index[2]["upload_time"] = "2025-01-01T00:00:00Z"
        result = refresh_builds(self.seeds, self.seeds, self.fetch)
        self.assertEqual([item["build"]["version"] for item in result], ["1", "2"])
        self.assertEqual(self.downloads, ["linux-64/demo-2-x_0.conda"])
        self.downloads.clear()
        self.index.reverse()
        self.assertEqual(refresh_builds(self.seeds, result, self.fetch), result)
        self.assertEqual(self.downloads, [])
        self.assertEqual(refresh_builds(self.seeds, result, self.fetch, full=True), result)
        self.assertEqual(len(self.downloads), 2)

    def test_dependency_change_reuses_only_files(self):
        self.seed["attrs"]["depends"] = ["libz", "libbar"]
        result = refresh_builds(self.seeds, self.seeds, self.fetch)
        self.assertEqual(result[0]["build"]["depends"], ["libbar", "libz"])
        self.assertEqual(self.seeds[0]["build"]["depends"], ["libfoo"])
        self.assertEqual(self.downloads, [])

    def test_replacement_requires_matching_digest(self):
        replacement = self.archive + b"new"
        self.seed["sha256"] = hashlib.sha256(replacement).hexdigest()
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            refresh_builds(self.seeds, self.seeds, self.fetch)
        self.archives[self.seed["basename"]] = replacement
        result = refresh_builds(self.seeds, self.seeds, self.fetch)
        self.assertEqual(result[0]["build"]["sha256"], self.seed["sha256"])

    def test_withdrawn_build_is_not_reused(self):
        self.seed["labels"] = ["broken"]
        self.assertEqual(refresh_builds(self.seeds, self.seeds, self.fetch), [])
        self.assertEqual(self.downloads, [])

    def test_omission_requires_consistent_release_index(self):
        self.index = [dict(entry("2", b""), labels=["broken"])]
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            refresh_builds(self.seeds, self.seeds, self.fetch)
        self.release = [dict(self.seed, labels="broken")]
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            refresh_builds(self.seeds, self.seeds, self.fetch)
        self.release = [dict(self.seed, basename="osx-64/demo-1-x_0.conda")]
        self.assertEqual(refresh_builds(self.seeds, self.seeds, self.fetch), [])

    def test_invalid_index_cannot_remove_builds(self):
        for files in ([], [self.seed, self.seed], [dict(self.seed, labels="broken")],
                      [dict(self.seed, version="2")], [dict(self.seed, sha256="")]):
            with self.subTest(files=files), self.assertRaises(ValueError):
                self.index = files
                refresh_builds(self.seeds, self.seeds, self.fetch)
