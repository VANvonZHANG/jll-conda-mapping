import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from mapping.metadata import Listing
from mapping.metadata_cli import main


class MetadataCommand(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builds = json.loads(Path("projects/inputs.json").read_text())["builds"]

    def run_command(self, digest, *args):
        with patch("sys.argv", ["metadata", digest, *args]), redirect_stdout(io.StringIO()) as output:
            code = main()
        return code, json.loads(output.getvalue())

    def test_legacy_format_is_unchecked_without_a_request(self):
        digest = next(k for k, row in self.builds.items() if row["url"].endswith(".tar.bz2"))
        code, report = self.run_command(digest)
        self.assertEqual(code, 1)
        self.assertEqual(report["status"], "unchecked")
        self.assertEqual((report["requests"], report["body_bytes"]), (0, 0))
        self.assertNotIn("paths", report)

    def test_only_declarations_and_expected_identity_are_reported(self):
        digest = next(k for k, row in self.builds.items() if row["files"] and row["url"].endswith(".conda"))
        listing = Listing({"lib/example.so": "softlink"}, 3, 512)
        with patch("mapping.metadata_cli.inspect_build", return_value=listing):
            code, report = self.run_command(digest)
        self.assertEqual(code, 0)
        self.assertEqual(report["status"], "declared")
        self.assertEqual(report["expected_build"]["sha256"], digest)
        self.assertNotIn("files", report["expected_build"])
        self.assertEqual(report["archive_verification"], "unchecked")
        self.assertEqual(report["paths"], {"lib/example.so": "softlink"})

    def test_cache_hit_leaves_archive_verification_unchecked(self):
        digest = next(k for k, row in self.builds.items() if row["url"].endswith(".conda"))
        listing = Listing({"bin/tool": "hardlink"}, 3, 120)
        with tempfile.TemporaryDirectory() as cache, patch(
            "mapping.metadata_cli.inspect_build", return_value=listing
        ) as inspect:
            _, first = self.run_command(digest, "--cache", cache)
            _, repeat = self.run_command(digest, "--cache", cache)
        inspect.assert_called_once()
        self.assertFalse(first["cache_hit"])
        self.assertTrue(repeat["cache_hit"])
        self.assertEqual((repeat["requests"], repeat["body_bytes"]), (0, 0))
        self.assertEqual(repeat["archive_verification"], "unchecked")
        self.assertEqual(repeat["paths"], listing.paths)

    def test_unknown_digest_or_inconsistent_pin_fails_before_network_access(self):
        digest = next(iter(self.builds))
        bad = {"builds": {digest: dict(self.builds[digest], sha256="a" * 64)}}
        with patch("mapping.metadata_cli.inspect_build") as inspect, redirect_stderr(io.StringIO()):
            with patch.object(Path, "read_text", return_value=json.dumps(bad)):
                for key in ("not-a-digest", digest):
                    with self.assertRaises(SystemExit) as error:
                        self.run_command(key)
                    self.assertEqual(error.exception.code, 2)
            inspect.assert_not_called()
