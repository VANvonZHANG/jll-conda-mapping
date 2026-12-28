import json
import tempfile
import unittest
from pathlib import Path

from mapping.generate import ProductIndex
from mapping.rules import apply_rules, load_rules


RELEASE = {
    "uuid": "01234567-89ab-cdef-0123-456789abcdef",
    "version": "1.2.3+1",
    "source_tree": "a" * 40,
}
JLL = {
    **RELEASE,
    "platform": "x86_64-linux-gnu",
    "products": [
        {"name": "tool", "kind": "executable", "path": "bin/tool"},
        {"name": "lib", "kind": "library", "path": "lib/lib.so", "soname": "lib.so.1"},
    ],
}
BUILD = {"sha256": "b" * 64}
RULE = {
    **RELEASE, **BUILD,
    "id": "rename",
    "action": "alias",
    "product": "tool",
    "path": "bin/new",
    "reason": "The build renamed the executable.",
    "source": "https://example.org/change/1",
}
COMMAND = {"executable": True}


def parse(*rules):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "rules.toml"
        path.write_text("".join("[[rule]]\n" + "".join(
            f"{key} = {json.dumps(value)}\n" for key, value in rule.items()
        ) for rule in rules))
        return load_rules(path)


def index_for(files):
    return ProductIndex([{"build": BUILD, "files": files}])


class RuleTests(unittest.TestCase):
    def test_alias_and_add_keep_original_and_replay_in_stable_order(self):
        index = index_for({"bin/new": {"link_target": "real"}, "bin/real": COMMAND,
                           "opt/lib.so": {"executable": False}})
        automatic = index.compare(JLL)
        self.assertEqual(automatic["status"], "Unknown")
        add = {**RULE, "id": "library", "action": "add", "product": "lib", "path": "opt/lib.so"}
        effective = apply_rules(automatic, index, parse(RULE, add))
        self.assertEqual(effective["automatic"], index.compare(JLL))
        self.assertEqual(effective["rules"], [add, RULE])
        self.assertEqual(effective["status"], "Candidate")
        provider, = effective["providers"]
        self.assertEqual(provider["coverage"], "complete")
        self.assertEqual(provider["matches"], [
            {"product": "tool", "path": "bin/new", "via": "rule", "link_target": "real"},
            {"product": "lib", "path": "opt/lib.so", "via": "rule"},
        ])
        self.assertEqual(apply_rules(effective, index, parse(add, RULE)), effective)
        self.assertEqual(apply_rules(effective, index, {}), automatic)

    def test_correction_and_exclusion_recompute_coverage(self):
        index = index_for({"bin/tool": COMMAND, "bin/new": COMMAND, "lib/lib.so.1": {}})
        correct = {**RULE, "action": "correct"}
        exclude = {**RULE, "id": "wrong-lib", "action": "exclude", "product": "lib"}
        del exclude["path"]
        record = apply_rules(index.compare(JLL), index, parse(correct, exclude))
        provider, = record["providers"]
        self.assertEqual(provider["coverage"], "partial")
        self.assertEqual(provider["missing"], ["lib"])
        self.assertEqual(provider["matches"], [{"product": "tool", "via": "rule", "path": "bin/new"}])
        self.assertEqual(record["automatic"]["providers"][0]["matches"][1]["via"], "soname")
        exclude_tool = {**exclude, "id": "wrong-tool", "product": "tool"}
        removed = apply_rules(record, index, parse(exclude, exclude_tool))
        self.assertEqual(removed["status"], "Unknown")
        self.assertEqual(removed["providers"], [])
        self.assertEqual(removed["automatic"], index.compare(JLL))

    def test_exact_release_build_platform_and_failure_boundaries(self):
        index = index_for({"bin/new": COMMAND})
        original = index.compare(JLL)
        for change in ({"uuid": RELEASE["uuid"].replace("0", "9")}, {"version": "1.2.3+2"},
                       {"source_tree": "b" * 40}, {"sha256": "c" * 64}):
            with self.subTest(change=change):
                self.assertEqual(apply_rules(original, index, parse({**RULE, **change})), original)
        rules = parse(RULE)
        for record in (index.compare({**JLL, "platform": "other"}),
                       index.compare({**JLL, "products": [], "unresolved": "failed"}),
                       {**original, "status": "Revoked"}, {**original, "status": "Incompatible"}):
            self.assertEqual(apply_rules(record, index, rules), record)
        withdrawn = ProductIndex([])
        self.assertEqual(apply_rules(withdrawn.compare(JLL), withdrawn, rules), original)

    def test_rule_must_resolve_in_the_selected_build(self):
        for files in ({}, {"bin/new": {"executable": False}},
                      {"bin/new": {"link_target": "../../escape"}},
                      {"bin/new": {"link_target": "new"}}, {"bin/new": {"link_target": "absent"}}):
            index = ProductIndex([{"build": BUILD, "files": files},
                                  {"build": {"sha256": "c" * 64}, "files": {"bin/new": COMMAND}}])
            with self.subTest(files=files), self.assertRaisesRegex(ValueError, "usable file"):
                apply_rules(index.compare(JLL), index, parse(RULE))
        index = index_for({"lib/lib.so.1": {}})
        with self.assertRaisesRegex(ValueError, "usable file"):
            apply_rules(index.compare(JLL), index, parse(
                {**RULE, "action": "correct", "product": "lib", "path": "lib/missing.so"}))

    def test_wrong_action_or_product_rejects_generation(self):
        index = index_for({"bin/tool": COMMAND, "bin/new": COMMAND, "opt/new": COMMAND})
        for change in ({"product": "other"}, {"product": "lib", "path": "opt/new"},
                       {"action": "add"}, {"action": "correct", "path": "bin/tool"},
                       {"action": "correct", "product": "lib"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                apply_rules(index.compare(JLL), index, parse({**RULE, **change}))

    def test_empty_rules_are_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rules.toml"
            path.write_text("rule = []")
            self.assertEqual(load_rules(path), {})
            for text in ("", "rules = []", "[rule]", "rule = []\napproved = true"):
                path.write_text(text)
                with self.subTest(text=text), self.assertRaises(ValueError):
                    load_rules(path)

    def test_invalid_toml_scope_evidence_and_conflicts(self):
        for change in ({"action": "approve"}, {"approved": True}, {"action": "exclude"},
                       {"id": ""}, {"version": "*"}, {"uuid": "x"}, {"sha256": "*" * 64},
                       {"source_tree": "a"}, {"reason": " "}, {"product": 7},
                       {"source": "file:///tmp/issue"}, {"source": "https://user@example.org"},
                       {"source": "https://"}, {"source": "https://example.org:bad"},
                       {"path": "/absolute"}, {"path": "lib/../bin/tool"},
                       {"path": "bin//tool"}, {"path": "bin/./tool"}, {"path": r"C:\file"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse({**RULE, **change})
        for field in RULE:
            with self.subTest(missing=field), self.assertRaises(ValueError):
                parse({k: v for k, v in RULE.items() if k != field})
        for change in ({"product": "lib"}, {"id": "another"}):
            with self.subTest(conflict=change), self.assertRaisesRegex(ValueError, "Duplicate"):
                parse(RULE, {**RULE, **change})
