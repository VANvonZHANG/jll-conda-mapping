import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator


class CandidateFormat(unittest.TestCase):
    def setUp(self):
        schema = json.loads(Path("schema/candidates-v1.json").read_text())
        Draft202012Validator.check_schema(schema)
        self.validator = Draft202012Validator(schema)
        self.jll = {
            "name": "Example_jll", "uuid": "12345678-1234-1234-1234-123456789abc",
            "version": "1.0.0+2", "source_tree": "a" * 40, "commit": "b" * 40,
            "platform": "x86_64-linux-gnu", "artifact": "Example",
            "artifact_tree": "c" * 40, "declaration": "wrapper",
            "products": [{"kind": "executable", "name": "demo", "path": "bin/demo"}],
        }
        self.build = {
            "channel": "conda-forge", "subdir": "linux-64", "name": "tools",
            "version": "1.0", "build": "abc_1", "sha256": "d" * 64, "depends": [],
            "url": "https://conda.anaconda.org/conda-forge/linux-64/tools-1.0-abc_1.conda",
        }
        self.provider = {
            "build": self.build, "coverage": "complete", "missing": [],
            "matches": [{"product": "demo", "path": "bin/demo", "via": "path"}],
        }
        self.record = {"jll": self.jll, "status": "Candidate", "providers": [self.provider]}
        self.data = {
            "format": 1, "generator": "0.1.0", "general_commit": "e" * 40,
            "records": [self.record],
        }

    def test_complete_candidate(self):
        self.validator.validate(self.data)

    def test_unknown_needs_reason_and_no_providers(self):
        self.record.update(status="Unknown", reason="outside sample")
        self.assertFalse(self.validator.is_valid(self.data))
        self.record["providers"] = []
        self.validator.validate(self.data)
        del self.record["reason"]
        self.assertFalse(self.validator.is_valid(self.data))

    def test_invalid_or_unreviewed_claims(self):
        for obj, key, value in [
            (self.record, "approved", True), (self.record, "status", "Verified"),
            (self.jll, "uuid", "unknown"), (self.jll, "products", []),
            (self.provider, "missing", ["demo"]), (self.build, "sha256", "short"),
            (self.provider["matches"][0], "path", "../bin/demo"),
        ]:
            with self.subTest(key=key):
                original = obj.copy()
                obj[key] = value
                self.assertFalse(self.validator.is_valid(self.data))
                obj.clear()
                obj.update(original)
        del self.build["sha256"]
        self.assertFalse(self.validator.is_valid(self.data))
