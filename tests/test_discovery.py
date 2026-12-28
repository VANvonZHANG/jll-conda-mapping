import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

from mapping.discovery import discover
from mapping.evidence import assess, subject
from mapping.generate import ProductIndex


A, B, C = (letter * 64 for letter in "abc")
JLL = {"source_tree": "0" * 40, "products": [
    {"name": "lib", "kind": "library", "path": "lib/x.so", "soname": "x.so.2"},
    {"name": "tool", "kind": "executable", "path": "bin/tool"},
]}


def inventory(sha, files):
    return {"build": {"sha256": sha, "name": sha[:4]}, "files": files}


class Discovery(unittest.TestCase):
    def test_split_declarations_and_competing_owners_remain_unverified(self):
        declarations = {B: {"paths": {"bin/tool": "hardlink", "lib/x.so": "softlink"}},
                        A: {"paths": {"lib/x.so": "hardlink", "lib/x.so.2": "hardlink"}},
                        C: {"reason": "HTTP 403"}}
        result = discover(JLL, declarations)
        self.assertEqual([(m["product"], m["via"], m["owner"], m["ambiguous"])
                          for m in result["declared"]], [
            ("lib", "path", A, True), ("lib", "path", B, True),
            ("lib", "soname", A, False), ("tool", "path", B, False),
        ])
        for m in result["declared"]:
            self.assertIsNone(m["link_target"])
            self.assertIsNone(m["executable"])
        self.assertEqual(result["unchecked"], {C: "HTTP 403"})
        self.assertEqual(result["verified"]["coverage"], "unknown")
        self.assertEqual(result["verified"]["matches"], [])
        with self.assertRaises(ValueError):
            subject(result, {"lib": A})
        with self.assertRaises(ValidationError):
            assess(None, result["declared"], ["product", "runtime"])

    def test_mixed_evidence_cannot_repair_a_broken_link_or_set_execute_bits(self):
        declarations = {A: {"paths": {"bin/tool": "hardlink", "lib/x.so": "softlink"}}}
        broken = inventory(A, {"bin/tool": {"executable": False}, "lib/x.so": {"link_target": "real"}})
        result = discover(JLL, declarations, [broken])
        self.assertEqual(result["verified"]["coverage"], "none")
        target = inventory(B, {"lib/real": {"executable": False}})
        selected = [broken, target]
        result = discover(JLL, declarations, selected)
        self.assertEqual(result["verified"], ProductIndex(selected).coverage(JLL, [A, B]))
        self.assertEqual(result["verified"]["missing"], ["tool"])
        self.assertEqual([h["owner"] for h in result["verified"]["matches"][0]["chain"]], [A, B])

    def test_conflicting_verified_owners_and_malformed_inputs(self):
        files = {"bin/tool": {"executable": True}}
        with self.assertRaisesRegex(ValueError, "overlap"):
            discover(JLL, {}, [inventory(A, files), inventory(B, files)])
        for entry in ("hardlink", {}, {"executable": None}, {"link_target": None}):
            with self.assertRaises(ValueError):
                discover(JLL, {}, [inventory(A, {"bin/tool": entry})])
        for declarations in ({"bad": {"paths": {}}}, {A: {"paths": {"../x": "hardlink"}}},
                             {A: {"paths": files}}, {B: {"reason": ""}},
                             {C: {"paths": {}, "verified": True}}):
            with self.assertRaises(ValueError):
                discover(JLL, declarations)
        self.assertFalse(discover(JLL, {A: {"paths": {"bin/tool": "directory"}}})["declared"])

    def test_schema_rejects_promotions(self):
        validator = Draft202012Validator(json.loads(Path("schema/discovery-v1.json").read_text()))
        result = discover(JLL, {A: {"paths": {"bin/tool": "hardlink"}}})
        validator.validate(result)
        for field in ("approval", "runtime", "binary", "status"):
            with self.assertRaises(ValidationError):
                validator.validate({**result, field: "Verified"})
        for field in ("executable", "link_target", "verified"):
            hit = {**result["declared"][0], field: True}
            with self.assertRaises(ValidationError):
                validator.validate({**result, "declared": [hit]})

    def test_offline_lock_scoping_and_replay(self):
        report = json.loads(Path("projects/report.json").read_text())
        repo, env = "ComPWA/report", "default"
        rows = report["projects"][repo]["environments"][env]["rows"]
        row = next(r for r in rows if r["coverage"] == "complete")
        match = row["matches"][0]
        declaration = {"paths": {match["path"]: "hardlink"}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.json"
            path.write_text(json.dumps({match["owner"]: declaration, A: declaration}))
            command = [sys.executable, "-m", "mapping.discovery", row["source_tree"], str(path)]
            output = subprocess.check_output([*command, "--environment", repo, env])
            path.write_text(f'{{"{A}": {{}}, "{A}": {{"paths": {{}}}}}}')
            failure = subprocess.run(command, capture_output=True)
            self.assertEqual(failure.returncode, 2)
            self.assertIn(b"Duplicate declaration key", failure.stderr)
        result = json.loads(output)
        self.assertEqual(result["verified"]["matches"], row["matches"])
        self.assertEqual(set(result["unchecked"].values()), {"No declaration supplied"})
        self.assertEqual({m["owner"] for m in result["declared"]}, {match["owner"]})
