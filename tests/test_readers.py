import hashlib
import io
import json
import tarfile
import unittest
import zipfile
from pathlib import Path

from jsonschema import Draft202012Validator

from mapping.conda import read_build
from mapping.julia import manifest_build, read_jll, select_artifact, wrapper_products


class Requirements(unittest.TestCase):
    def test_static_products_or_unknown(self):
        text = '''JLLWrappers.@declare_library_product(foo, "libfoo.so.2")
    JLLWrappers.@init_library_product(foo, "lib/libfoo.so", RTLD_LAZY,)
'''
        self.assertEqual(wrapper_products(text), [
            {"name": "foo", "kind": "library", "path": "lib/libfoo.so", "soname": "libfoo.so.2"}
        ])
        self.assertEqual(wrapper_products(text.replace('"lib/libfoo.so"', 'joinpath(a, b)')), [])
        self.assertEqual(wrapper_products(text + "JLLWrappers.@declare_file_product(data)"), [])

    def test_unselected_variant_even_when_only_one_is_listed(self):
        linux = {"arch": "x86_64", "os": "linux", "libc": "glibc", "git-tree-sha1": "a" * 40}
        other = {**linux, "libc": "musl"}
        self.assertIn("unresolved", select_artifact([other]))
        self.assertIn("mpi", select_artifact([{**linux, "mpi": "mpich"}])["unresolved"])
        self.assertEqual(select_artifact([linux, other]), {"artifact_tree": "a" * 40})

    def test_declared_artifact_must_agree(self):
        build = {
            "platform": "x86_64-linux-gnu", "artifact": {"treehash": "sha1:" + "a" * 40},
            "src_version": "2.3", "products": [{"name": "run", "type": "executable", "path": "bin/run"}],
        }
        data = {"format_version": "1.0", "builds": [build]}
        self.assertEqual(manifest_build(data, "a" * 40)["upstream_version"], "2.3")
        with self.assertRaisesRegex(ValueError, "disagree"):
            manifest_build(data, "b" * 40)

    def test_wrong_source_tree(self):
        pin = {"name": "Demo_jll", "version": "1.2+2", "commit": "a" * 40}
        data = {
            "Package.toml": b'name="Demo_jll"\nrepo="https://github.com/JuliaBinaryWrappers/Demo_jll.jl.git"',
            "Versions.toml": b'["1.2+2"]\ngit-tree-sha1="abc"',
            pin["commit"]: json.dumps({"sha": pin["commit"], "commit": {"tree": {"sha": "def"}}}),
        }
        with self.assertRaisesRegex(ValueError, "source tree"):
            read_jll(pin, "c" * 40, lambda url: data[url.split("/")[-1]])


def demo_archive(name="demo"):
    archive = io.BytesIO()
    paths = {"paths": [{"_path": "bin/demo", "path_type": "hardlink"}]}
    with zipfile.ZipFile(archive, "w") as package:
        for part, path, content in [
            ("info", "info/paths.json", json.dumps(paths).encode()),
            ("pkg", "bin/demo", b"example"),
        ]:
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:zst") as tar:
                member = tarfile.TarInfo(path)
                member.size = len(content)
                member.mode = 0o755
                tar.addfile(member, io.BytesIO(content))
            package.writestr(f"{part}-{name}-1-x_0.tar.zst", buf.getvalue())
    return archive.getvalue()


class Ownership(unittest.TestCase):
    def test_read_only_verified_archive(self):
        archive = demo_archive()
        digest = hashlib.sha256(archive).hexdigest()
        entry = {
            "basename": "linux-64/demo-1-x_0.conda", "labels": ["main"], "sha256": digest,
            "attrs": {"subdir": "linux-64", "build": "x_0", "depends": ["libfoo"]},
        }

        def fetch(url):
            if url.endswith(".conda"):
                return archive
            return json.dumps({"distributions": [entry]})

        result = read_build("demo-1-x_0", digest, fetch)
        self.assertEqual(result["files"], {"bin/demo": {"executable": True}})
        self.assertEqual(result["build"]["depends"], ["libfoo"])
        archive += b"changed"
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            read_build("demo-1-x_0", digest, fetch)
        with self.assertRaisesRegex(ValueError, "Unrecognized"):
            read_build("demo-1-x_0", "0" * 64, fetch)

    def test_snapshot_matches_pins_and_schema(self):
        pins = json.loads(Path("sample/pins.json").read_text())
        snapshot = json.loads(Path("sample/inputs.json").read_text())
        schema = json.loads(Path("schema/candidates-v1.json").read_text())
        self.assertEqual(snapshot["general_commit"], pins["general_commit"])
        for key, group in [("jll", snapshot["jlls"]), ("build", [b["build"] for b in snapshot["builds"]])]:
            validator = Draft202012Validator({"$defs": schema["$defs"], "$ref": f"#/$defs/{key}"})
            for item in group:
                validator.validate(item)
        for pin, jll in zip(pins["jlls"], snapshot["jlls"], strict=True):
            self.assertTrue(pin.items() <= jll.items())
        builds = [b["build"] for b in snapshot["builds"]]
        self.assertEqual({f"{b['name']}-{b['version']}-{b['build']}": b["sha256"] for b in builds},
                         pins["builds"])
