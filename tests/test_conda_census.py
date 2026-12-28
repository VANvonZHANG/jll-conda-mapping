import hashlib
import io
import json
import tempfile
import unittest
from compression import zstd
from pathlib import Path
from unittest.mock import patch

from mapping import conda_census as census
from mapping.refresh import stage


def example():
    row = {"name": "libdemo", "version": "1.0", "build": "x_1", "build_number": 1,
           "subdir": "linux-64", "sha256": "b" * 64, "size": 100, "depends": []}
    return json.dumps({
        "info": {"subdir": "linux-64"}, "repodata_version": 1,
        "packages": {"libdemo-1.0-x_1.tar.bz2": row},
        "packages.conda": {"libdemo-1.0-x_1.conda": {**row, "sha256": "a" * 64},
                           "libdemo-1.0-x_2.conda": {**row, "build": "x_2"}},
        "removed": ["old-1.0-x_1.conda"],
    }).encode()


class Census(unittest.TestCase):
    def setUp(self):
        self.raw = example()
        self.body = zstd.compress(self.raw)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "census"
        self.opener = self.enterContext(patch.object(census, "build_opener"))
        self.open = self.opener.return_value.open
        self.enterContext(patch("sys.stdout", new_callable=io.StringIO))

    def serve(self, body, status=200, **headers):
        stream = io.BytesIO(body)
        stream.status = status
        stream.headers = {"Content-Length": str(len(body)), **headers}
        self.open.return_value = stream

    def run_cli(self, *args):
        with patch("sys.argv", ["conda-census", *map(str, args)]):
            census.main()

    def test_one_index_request_and_offline_replay(self):
        digest = hashlib.sha256(self.body).hexdigest()
        self.serve(self.body)
        self.run_cli("--collect", self.root, "--expect-sha256", digest)
        self.open.assert_called_once()
        req = self.open.call_args.args[0]
        self.assertEqual(req.full_url, "https://conda.anaconda.org/conda-forge/linux-64/repodata.json.zst")
        self.assertEqual(req.get_header("Accept-encoding"), "identity")
        self.assertIsNone(self.opener.call_args.args[0].redirect_request(req, None, 302, "", {}, "https://other/"))
        self.open.side_effect = AssertionError("Unexpected network read")
        self.run_cli("--replay", self.root)
        self.assertEqual({p.name for p in self.root.iterdir()}, {"source.json", "report.json", "releases.json"})
        source = json.loads((self.root / "source.json").read_text())["source"]
        self.assertEqual(source["body_sha256"], digest)
        self.assertEqual(source["json_sha256"], hashlib.sha256(self.raw).hexdigest())
        self.assertEqual(source["json_bytes"], len(self.raw))
        report = json.loads((self.root / "report.json").read_text())
        self.assertEqual((report["variants"], report["listed_archives"], report["dual_format_variants"]), (2, 3, 1))
        self.assertEqual(report["formats"]["conda"]["removed_only"], 1)
        self.assertEqual((report["package_requests"], report["manifests_read"]), (0, 0))
        self.assertEqual((report["file_coverage"], report["approval"]), ("unchecked", "unchecked"))

    def test_corrupt_or_changed_source_never_replaces_a_good_census(self):
        self.serve(self.body)
        self.run_cli("--collect", self.root)
        old = census.replay(self.root)
        for data, status, headers in (
            (self.body, 206, {}), (self.body, 200, {"Content-Encoding": "gzip"}),
            (self.body, 200, {"Content-Length": str(len(self.body) + 1)}),
            (self.body[:-1], 200, {}),
        ):
            self.serve(data, status, **headers)
            with self.assertRaises((ValueError, EOFError, zstd.ZstdError)):
                self.run_cli("--collect", self.root)
        self.serve(self.body)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.run_cli("--collect", self.root, "--expect-sha256", "0" * 64)
        self.assertEqual(census.replay(self.root), old)

    def test_extra_files_and_symlinks_are_rejected(self):
        self.serve(self.body)
        self.run_cli("--collect", self.root)
        extra = self.root / "extra"
        extra.write_bytes(b"unexpected")
        with self.assertRaisesRegex(ValueError, "exactly three"):
            census.replay(self.root)
        extra.unlink()
        target = self.root / "source.json"
        outside = target.rename(self.root.parent / "original")
        target.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "regular"):
            census.replay(self.root)

    def test_collection_limits(self):
        for name in ("MAX_BODY", "MAX_JSON"):
            self.serve(self.body)
            with patch.object(census, name, 8), self.assertRaises(ValueError):
                self.run_cli("--collect", self.root)
            self.assertFalse(self.root.exists())

    def test_inconsistent_or_modified_inputs_fail_offline(self):
        self.serve(self.body)
        metadata, releases = census.collect()
        stage(self.root, census.snapshot(metadata, releases))
        for filename in ("releases.json", "source.json", "report.json"):
            path = self.root / filename
            old = path.read_bytes()
            path.write_bytes(old + b" ")
            with self.assertRaisesRegex(ValueError, "offline replay"):
                census.replay(self.root)
            path.write_bytes(old)
        for counts in ([1, 1, 0], [1, False, 1], [1, 0, -1], [1, 0], [0, 0, 0]):
            with self.assertRaises(ValueError):
                census.report(metadata, {"libdemo": {"1.0": counts}})
        metadata["formats"]["conda"]["incomplete"] = 1
        with self.assertRaises(ValueError):
            census.report(metadata, releases)
