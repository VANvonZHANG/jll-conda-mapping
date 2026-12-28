import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from mapping import registry
from mapping.live_channel import CHANNEL_READER_VERSION
from mapping.refresh import read_json, refresh, update_scans
from mapping.verify import check_channel
from test_live_channel import entry
from test_metadata import PAYLOAD, URL, archive
from test_refresh import archive as registry_archive
from test_selective_julia import TREE_URL, responses
from test_tree import ENTRY, UUID


class RoutinePolicy(unittest.TestCase):
    def test_daily_and_weekly_requests_skip_the_payload(self):
        revision = "1" * 40
        data = archive()
        index = entry("1", data)
        seed = {"build": {"name": "demo", "url": URL, "version": "1"}}
        previous = {"reader_version": CHANNEL_READER_VERSION, "builds": []}
        inputs = {
            "sample/inputs.json": {"builds": [seed], "jlls": []}, "data/builds.json": {"builds": []},
            "data/general.json": {"packages": {}}, "data/scans.json": {"scans": {}},
            "data/channel.json": previous,
        }
        registry = registry_archive({
            "general/Registry.toml": f'[packages]\n{UUID} = {{name="Demo_jll",path="jll/D/Demo_jll"}}',
            "general/jll/D/Demo_jll/Versions.toml": f'["1.2.3"]\ngit-tree-sha1="{"a" * 40}"',
        })
        remote = {
            f"https://codeload.github.com/JuliaRegistries/General/tar.gz/{revision}": registry,
            "https://api.anaconda.org/package/conda-forge/demo": json.dumps({"name": "demo", "files": [index]}),
        }
        sources = responses()

        def serve(opener, request, timeout):
            if request.full_url != URL:
                response = io.BytesIO(sources[request.full_url])
                response.status = 200
                return response
            interval = request.get_header("Range")
            self.assertRegex(interval, r"^bytes=\d+-\d+$")
            start, end = map(int, interval[6:].split("-"))
            self.assertTrue(end < data.index(PAYLOAD) or start >= data.index(PAYLOAD) + len(PAYLOAD))
            response = io.BytesIO(data[start:end + 1])
            response.status = 206
            response.headers = {"Content-Range": f"bytes {start}-{end}/{len(data)}"}
            return response

        def trusted(name):
            return previous if name == "data/channel.json" else read_json(name)

        with (
            patch("mapping.refresh.read_json", inputs.__getitem__),
            patch("mapping.verify.read_json", trusted),
            patch("urllib.request.OpenerDirector.open", serve),
        ):
            for full in (False, True):
                files = refresh(revision, fetch=remote.__getitem__, full=full)
                channel = json.loads(files["data/channel.json"])
                check_channel(channel, [seed])
                record = channel["declarations"][index["sha256"]]
                self.assertEqual(record["paths"]["bin/demo"], "hardlink")
                self.assertEqual(channel["builds"], [])
                self.assertEqual(json.loads(files["data/scans.json"])["scans"][UUID]["jll"]["name"], "Demo_jll")
                record["files"] = {}
                with self.assertRaises(ValueError):
                    check_channel(channel, [seed])
                del record["files"]
                record["paths"]["../escape"] = "softlink"
                with self.assertRaises(ValueError):
                    check_channel(channel, [seed])

    def test_missing_file_is_retryable_but_rate_limits_abort(self):
        general = {"general_commit": "1" * 40, "packages": {UUID: ENTRY}}
        previous = {"scans": {}}
        with patch("mapping.selective_julia.build_opener") as opener:
            fetch = opener.return_value.open
            fetch.side_effect = HTTPError(TREE_URL, 404, "Missing", {}, None)
            pending = update_scans(general, previous, self.fail)
            self.assertEqual(pending["scans"][UUID], {"reason": "Declaration unavailable"})
            fetch.side_effect = HTTPError(TREE_URL, 429, "Limited", {}, None)
            with self.assertRaisesRegex(ValueError, "429"):
                update_scans(general, pending, self.fail)

    def test_incomplete_archive_scan_cannot_replace_the_published_snapshot(self):
        failed = {"scans": {UUID: {"reason": "HTTP 503"}}}
        with (
            patch("sys.argv", ["registry", "scan", "--verify-archives"]),
            patch("mapping.registry.scan", return_value=(failed, 0)),
            patch("pathlib.Path.write_bytes") as write,
            self.assertRaisesRegex(ValueError, "Incomplete scan"),
        ):
            registry.main()
        write.assert_not_called()

    def test_archive_rebuilds_require_explicit_permission(self):
        for command in (["mapping.collect"], ["mapping.channel"], ["mapping.registry", "scan"],
                        ["mapping.qualify", "--collect", "unused"]):
            result = subprocess.run([sys.executable, "-m", *command], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"--verify-archives", result.stderr)
        workflow = Path(".github/workflows/refresh.yml").read_text()
        self.assertNotIn("--verify-archives", workflow)
        self.assertIn("pixi run --locked refresh", workflow)
