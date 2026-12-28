import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mapping.assess import explain, local_record
from mapping.publish import encode


class AssessmentCLI(unittest.TestCase):
    def setUp(self):
        candidates = json.loads(Path("sample/candidates.json").read_bytes())
        self.record = next(r for r in candidates["records"] if r["jll"]["name"] == "Zstd_jll")
        self.jll = self.record["jll"]
        self.sha = self.record["providers"][0]["build"]["sha256"]
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        uuid = self.jll["uuid"]
        path = f"conda-forge/{uuid[0]}.json"
        self.shard = self.root / path
        self.shard.parent.mkdir()
        blob = encode({"entries": {uuid: {"history": [self.record]}}})
        self.shard.write_bytes(blob)
        index = {"sha256": {path: hashlib.sha256(blob).hexdigest()}}
        (self.root / "index.json").write_bytes(encode(index))

    def test_check_frozen_release_and_report_untested_commands(self):
        args = [sys.executable, "-m", "mapping.assess", self.jll["uuid"], self.jll["version"],
                "--views", self.root, "--provider", f"zstd={self.sha}", "--check", "runtime"]
        result = json.loads(subprocess.check_output(args))
        self.assertEqual(result["status"], "Candidate")
        self.assertEqual(result["missing"], ["runtime"])
        self.assertEqual(result["scope"]["jll"]["version"], "1.5.7+2")
        self.assertNotIn("approved", result)
        bad = subprocess.run(args + args[-4:-2], capture_output=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn(b"one PRODUCT", bad.stderr)

    def test_unknown_version_and_stale_shard(self):
        uuid = self.jll["uuid"]
        missing = local_record(self.root, uuid, "0.0.0+999")
        result = explain(missing, {"libzstd": self.sha}, [], ["interface"])
        self.assertEqual(result["status"], "Unknown")
        self.shard.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "differs"):
            local_record(self.root, uuid, self.jll["version"])
