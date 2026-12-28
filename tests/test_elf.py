import hashlib
import io
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from mapping.elf import inspect_pair, tool_version


def archive(data, compression, target="libdemo.so.1"):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode=f"w:{compression}") as tar:
        link = tarfile.TarInfo("lib/libdemo.so")
        link.type = tarfile.SYMTYPE
        link.linkname = target
        tar.addfile(link)
        library = tarfile.TarInfo("lib/libdemo.so.1")
        library.size = len(data)
        tar.addfile(library, io.BytesIO(data))
    return buf.getvalue()


class Qualification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as root:
            script = Path(root) / "version"
            script.write_text("DEMO_1 { global: demo; local: *; };")
            output = Path(root) / "library"
            subprocess.run([
                "cc", "-shared", "-fPIC", "-x", "c", "-", "-o", output,
                "-Wl,-soname,libdemo.so.1", f"-Wl,--version-script={script}",
            ], input=b'extern int puts(const char *); int demo(void) { return puts("demo"); }', check=True)
            cls.data = output.read_bytes()

    def setUp(self):
        self.product = {"kind": "library", "name": "demo", "path": "lib/libdemo.so"}
        self.jll = {
            "name": "Demo_jll", "platform": "x86_64-linux-gnu", "commit": "a" * 40,
            "artifact": "Demo", "artifact_tree": "b" * 40, "products": [self.product],
        }
        self.build = {
            "name": "demo", "version": "1", "build": "x_0",
            "subdir": "linux-64", "channel": "conda-forge",
            "url": "https://conda.anaconda.org/conda-forge/linux-64/demo-1-x_0.conda",
        }
        self.item = {"build": self.build, "files": {
            "lib/libdemo.so": {"link_target": "libdemo.so.1"},
            "lib/libdemo.so.1": {"executable": False},
        }}
        self.manifest = ("https://raw.githubusercontent.com/JuliaBinaryWrappers/Demo_jll.jl/"
                         + self.jll["commit"] + "/Artifacts.toml")
        self.source = "https://github.com/JuliaBinaryWrappers/Demo_jll.jl/releases/download/v1/demo.tar.gz"
        native = archive(self.data, "gz")
        package = io.BytesIO()
        with zipfile.ZipFile(package, "w") as file:
            file.writestr("pkg-demo-1-x_0.tar.zst", archive(self.data, "zst"))
        self.build["sha256"] = hashlib.sha256(package.getvalue()).hexdigest()
        manifest = f'''[[Demo]]
arch = "x86_64"
os = "linux"
libc = "glibc"
git-tree-sha1 = "{"b" * 40}"
[[Demo.download]]
url = "{self.source}"
sha256 = "{hashlib.sha256(native).hexdigest()}"
'''
        self.responses = {
            self.manifest: manifest.encode(), self.source: native, self.build["url"]: package.getvalue(),
        }

    def inspect(self):
        return inspect_pair(self.jll, self.item, self.product, self.responses.__getitem__)

    def test_read_both_archives_and_keep_symbol_versions(self):
        pair = self.inspect()
        self.assertIn("GNU readelf", tool_version())
        for side, url in (("native", self.source), ("provider", self.build["url"])):
            result = pair[side]
            self.assertEqual(result["url"], url)
            self.assertEqual(result["sha256"], hashlib.sha256(self.responses[url]).hexdigest())
            self.assertEqual(result["file_sha256"], hashlib.sha256(self.data).hexdigest())
            self.assertEqual(result["path"], "lib/libdemo.so.1")
            self.assertEqual(result["soname"], "libdemo.so.1")
            self.assertIn("ELF64", result["machine"])
            self.assertIn("libc.so.6", result["needed"])
            self.assertIn("demo@@DEMO_1", result["exports"])
            self.assertEqual(result["functions"], ["demo@@DEMO_1"])
            self.assertFalse(any(name.startswith("puts") for name in result["exports"]))

    def test_damaged_downloads(self):
        for url in (self.source, self.build["url"]):
            original = self.responses[url]
            self.responses[url] += b"corrupt"
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "digest mismatch"):
                self.inspect()
            self.responses[url] = original

    def test_wrong_platform_or_tree(self):
        for key, value in (("artifact_tree", "c" * 40), ("platform", "aarch64-linux-gnu")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                inspect_pair({**self.jll, key: value}, self.item, self.product, self.responses.__getitem__)
        self.responses[self.manifest] = self.responses[self.manifest].replace(b"glibc", b"musl")
        with self.assertRaisesRegex(ValueError, "native artifact"):
            self.inspect()

    def test_unsafe_links_and_inconsistent_inventory(self):
        link = self.item["files"]["lib/libdemo.so"]
        for target in ("../../escape", "/outside", "libdemo.so", "./libdemo.so.1"):
            link["link_target"] = target
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.inspect()

    def test_native_link_must_resolve_in_the_archive(self):
        digest = hashlib.sha256(self.responses[self.source]).hexdigest()
        native = archive(self.data, "gz", "../../escape")
        self.responses[self.source] = native
        self.responses[self.manifest] = self.responses[self.manifest].replace(
            digest.encode(), hashlib.sha256(native).hexdigest().encode()
        )
        with self.assertRaisesRegex(ValueError, "unsafe library"):
            self.inspect()

    def test_reject_commands(self):
        self.product["kind"] = "executable"
        with self.assertRaisesRegex(ValueError, "declared library"):
            self.inspect()
