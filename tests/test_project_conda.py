import hashlib
import io
import json
import tarfile
import unittest

from mapping.project_conda import inventories, reachable
from test_readers import demo_archive


def legacy_archive():
    buf = io.BytesIO()
    paths = []
    with tarfile.open(fileobj=buf, mode="w:bz2") as archive:
        for path, kind, target, path_type in [
            ("lib", tarfile.DIRTYPE, "", "directory"),
            ("lib/alias", tarfile.SYMTYPE, "../bin/demo", "softlink"),
            ("bin/tool", tarfile.REGTYPE, "", "hardlink"),
            ("bin/copy", tarfile.LNKTYPE, "bin/tool", "hardlink"),
        ]:
            member = tarfile.TarInfo(path)
            member.type = kind
            member.linkname = target
            member.mode = 0o755
            archive.addfile(member)
            paths.append({"_path": path, "path_type": path_type})
        manifest = json.dumps({"paths": paths}).encode()
        member = tarfile.TarInfo("info/paths.json")
        member.size = len(manifest)
        archive.addfile(member, io.BytesIO(manifest))
    return buf.getvalue()


def build(name, data):
    return {"url": "https://example.org/" + name, "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}


class LockedArchives(unittest.TestCase):
    def test_transitive_owners_across_formats(self):
        legacy, current = legacy_archive(), demo_archive()
        first = build("links-1-x.tar.bz2", legacy)
        second = build("demo-1-x_0.conda", current)
        builds = {b["sha256"]: b for b in (first, second)}
        fetch = {first["url"]: legacy, second["url"]: current}.__getitem__
        inventory = inventories(builds, {"lib/alias", "bin/copy"}, fetch)
        self.assertEqual(inventory[first["sha256"]], {
            "lib/alias": {"link_target": "../bin/demo"},
            "bin/copy": {"executable": True},
        })
        self.assertEqual(inventory[second["sha256"]], {"bin/demo": {"executable": True}})
        self.assertEqual(inventories(builds, {"missing"}, fetch), dict.fromkeys(builds, {}))

    def test_reject_wrong_size_and_wrong_digest_before_reading_payload(self):
        data = demo_archive()
        item = build("demo-1-x_0.conda", data)
        for changed in (data + b"x", b"x" + data[1:]):
            with self.assertRaisesRegex(ValueError, "Locked archive mismatch"):
                inventories({item["sha256"]: item}, set(), lambda url: changed)

    def test_keep_alternative_owners_and_stop_at_cycles(self):
        first = {"lib/a": {"link_target": "b"}, "lib/b": {"link_target": "a"}}
        second = {"lib/a": {"link_target": "c"}, "lib/c": {"executable": False}}
        files = {"first": first, "second": second}
        self.assertEqual(reachable(files, {"lib/a"}), files)
