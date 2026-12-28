import io
import json
import tarfile
import tempfile
import unittest
from functools import partial
from pathlib import Path

from mapping.refresh import next_general, outputs, stage, update_scans

archive_scans = partial(update_scans, verify_archives=True)


def archive(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, text in files.items():
            member = tarfile.TarInfo(name)
            data = text.encode()
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))
    return buf.getvalue()


def entry(name, digest):
    return {"name": name, "version": "1.0.0", "source_tree": digest * 40,
            "path": f"jll/{name[0]}/{name}"}


A = "12345678-1234-1234-1234-123456789abc"
B = "22345678-1234-1234-1234-123456789abc"
C = "32345678-1234-1234-1234-123456789abc"
D = "42345678-1234-1234-1234-123456789abc"


class Refresh(unittest.TestCase):
    def setUp(self):
        self.packages = {A: entry("One_jll", "a"), B: entry("Two_jll", "b"), C: entry("Gone_jll", "c")}
        self.urls = []
        self.general = {"general_commit": "1" * 40, "packages": self.packages}
        self.previous = archive_scans(self.general, {"scans": {}}, self.fetch)
        self.urls.clear()

    def fetch(self, url):
        self.urls.append(url)
        uuid, tree = url.split("/")[-2:]
        name = self.packages[uuid]["name"]
        return archive({
            "Project.toml": f'name="{name}"\nuuid="{uuid}"\nversion="1.0.0"',
            "Artifacts.toml": f'[{name[:-4]}]\ngit-tree-sha1="{tree}"',
            "src/wrappers/any.jl": f'''JLLWrappers.@declare_file_product(file)
JLLWrappers.@init_file_product(file, "share/{tree}",)
''',
        })

    def test_incremental_and_full_views_agree_after_changes(self):
        self.packages[B] = entry("Two_jll", "e")
        self.packages[D] = entry("New_jll", "d")
        del self.packages[C]
        self.general["general_commit"] = "2" * 40
        delta = archive_scans(self.general, self.previous, self.fetch)
        self.assertEqual({url.split("/")[-2] for url in self.urls}, {B, D})
        self.assertEqual(set(delta["scans"]), {A, B, D})
        full = archive_scans(self.general, self.previous, self.fetch, full=True)
        self.assertEqual(delta, full)
        sample = {"general_commit": "1" * 40, "jlls": [self.previous["scans"][C]["jll"]]}
        files = outputs(self.general, delta, sample, {"builds": []})
        self.assertEqual(files, outputs(self.general, full, sample, {"builds": []}))
        self.assertNotIn(C, json.dumps(json.loads(files["mappings/v1/index.json"])))
        self.urls.clear()
        for _ in range(2):
            self.assertEqual(archive_scans(self.general, delta, self.fetch), delta)
        self.assertEqual(self.urls, [])

    def test_reader_change_invalidates_reuse(self):
        self.previous["reader_version"] = 0
        archive_scans(self.general, self.previous, self.fetch)
        self.assertEqual(len(self.urls), 3)

    def test_historical_withdrawal_and_unrelated_registry_commit(self):
        pin = self.previous["scans"][A]["jll"]

        def registry(yanked):
            return archive({
                "General/Registry.toml": f'[packages]\n{A}={{name="One_jll",path="jll/O/One_jll"}}',
                "General/jll/O/One_jll/Versions.toml": f'''["1.0.0"]
git-tree-sha1="{"a" * 40}"
yanked={yanked}
["2.0.0"]
git-tree-sha1="{"b" * 40}"
''',
            })

        active = next_general(self.general, [pin], "2" * 40, lambda _: registry("false"))
        same = next_general(active, [pin], "3" * 40, lambda _: registry("false"))
        self.assertEqual(active, same)
        removed = next_general(active, [pin], "4" * 40, lambda _: registry("true"))
        sample = {"general_commit": "1" * 40, "jlls": [pin]}
        for general, expected in [(active, 1), (removed, 0)]:
            scans = {"general_commit": general["general_commit"], "scans": {}}
            files = outputs(general, scans, sample, {"builds": []})
            self.assertEqual(json.loads(files["mappings/v1/coverage.json"])["historical_records"], expected)

    def test_failed_fetch_or_damaged_archive_aborts(self):
        def timeout(url):
            raise TimeoutError()

        for fetch in [timeout, lambda url: b"broken", lambda url: archive({}),
                      lambda url: archive({"Project.toml": "invalid"})]:
            with self.assertRaises(ValueError):
                archive_scans(self.general, self.previous, fetch, full=True)

    def test_full_check_rejects_changed_declarations_for_the_same_tree(self):
        def incomplete(url):
            uuid = url.split("/")[-2]
            name = self.packages[uuid]["name"]
            return archive({"Project.toml": f'name="{name}"\nuuid="{uuid}"\nversion="1.0.0"'})

        with self.assertRaisesRegex(ValueError, "immutable tree"):
            archive_scans(self.general, self.previous, incomplete, full=True)

    def test_interrupted_stage_and_retries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prior = root / "previous"
            prior.write_bytes(b"complete")
            dest = root / "next"
            with self.assertRaises(TypeError):
                stage(dest, {"data/one": b"new", "data/two": None})
            self.assertFalse(dest.exists())
            self.assertEqual(prior.read_bytes(), b"complete")
            for _ in range(2):
                stage(dest, {"data/one": b"new"})
                self.assertEqual((dest / "data/one").read_bytes(), b"new")
            with self.assertRaises(FileExistsError):
                stage(dest, {"data/one": b"changed"})
