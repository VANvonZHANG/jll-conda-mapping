import io
import tarfile
import unittest

from mapping.julia import read_tree


UUID = "12345678-1234-1234-1234-123456789abc"
ENTRY = {"name": "Demo_jll", "path": "jll/D/Demo_jll", "version": "1.2.3", "source_tree": "a" * 40}
PROJECT = f'name = "Demo_jll"\nuuid = "{UUID}"\nversion = "1.2.3"'
ARTIFACTS = f'''[[Demo]]
arch = "x86_64"
os = "linux"
libc = "glibc"
git-tree-sha1 = "{'b' * 40}"
'''
WRAPPER = "src/wrappers/x86_64-linux-gnu.jl"


def package(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as archive:
        for path, content in files.items():
            member = tarfile.TarInfo(path)
            data = content.encode()
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return buf.getvalue()


class PackageTrees(unittest.TestCase):
    def setUp(self):
        self.files = {
            "Project.toml": PROJECT,
            "Artifacts.toml": ARTIFACTS,
            WRAPPER: '''JLLWrappers.@declare_executable_product(demo)
JLLWrappers.@init_executable_product(demo, "bin/demo",)
''',
        }

    def read(self):
        url = f"https://storage.julialang.net/package/{UUID}/{'a' * 40}"
        return read_tree(UUID, ENTRY, {url: package(self.files)}.__getitem__)

    def test_content_addressed_wrapper(self):
        result = self.read()
        self.assertNotIn("commit", result)
        self.assertTrue(result["source_url"].endswith(f"/{UUID}/{'a' * 40}"))
        self.assertEqual(result["artifact_tree"], "b" * 40)
        self.assertEqual(result["products"], [{"kind": "executable", "name": "demo", "path": "bin/demo"}])

    def test_manifest_takes_precedence(self):
        self.files["JLL.toml"] = f'''name = "Demo"
version = "1.2.3"
format_version = "1.0"
[[builds]]
platform = "x86_64-linux-gnu"
src_version = "1.2.1"
artifact.treehash = "sha1:{'b' * 40}"
[[builds.products]]
type = "library"
name = "demo_lib"
path = "lib/libdemo.so"
'''
        result = self.read()
        self.assertEqual(result["upstream_version"], "1.2.1")
        self.assertEqual(result["products"][0]["name"], "demo_lib")
        self.files["JLL.toml"] = self.files["JLL.toml"].replace("b" * 40, "c" * 40)
        self.assertEqual(self.read()["products"], [])

    def test_unresolved_variant_and_missing_platform(self):
        self.files["Artifacts.toml"] += 'mpi = "mpich"'
        self.assertIn("mpi", self.read()["unresolved"])
        self.files["Artifacts.toml"] = ARTIFACTS.replace("glibc", "musl")
        self.assertEqual(self.read()["unresolved"], "No artifact for the target platform")

    def test_mismatched_identity_or_absent_metadata(self):
        for value in [UUID, "Demo_jll", "1.2.3"]:
            with self.subTest(value=value):
                self.files["Project.toml"] = PROJECT.replace(value, "other")
                self.assertIn("identity", self.read()["unresolved"])
        self.files["Project.toml"] = PROJECT
        del self.files[WRAPPER]
        self.assertIn("unresolved", self.read())
        self.assertIn("unresolved", read_tree(UUID, ENTRY, lambda url: b"bad archive"))

    def test_universal_file(self):
        self.files["Artifacts.toml"] = f'[Demo]\ngit-tree-sha1 = "{"b" * 40}"'
        self.files["src/wrappers/any.jl"] = '''JLLWrappers.@declare_file_product(header)
JLLWrappers.@init_file_product(header, "include/demo.h",)
'''
        self.assertEqual(self.read()["products"], [
            {"kind": "file", "name": "header", "path": "include/demo.h"},
        ])

    def test_legacy_split_paths_require_all_exports(self):
        self.files[WRAPPER] = '''export demo, run
const demo_splitpath = ["lib", "libdemo.so"]
demo_handle = C_NULL
const demo = "libdemo.so.1"
const run_splitpath = ["bin", "run"]
function run(f::Function)
end
'''
        self.assertEqual([p["kind"] for p in self.read()["products"]], ["library", "executable"])
        self.files[WRAPPER] += "export missing\n"
        self.assertIn("unresolved", self.read())
