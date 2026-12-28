import hashlib
import json
import unittest

from mapping.project_locks import locks


TREE = "1" * 40
UUID = "65b9de34-f998-4b29-a312-2dc156b3f274"
JULIA = "https://prefix.dev/julia-forge/linux-64/julia-1.11.0-h0_1.conda"
EXTRA = "https://conda.anaconda.org/conda-forge/noarch/data-files-2.0-h0_0.tar.bz2"


def read(version=7, extra=EXTRA, digest="a" * 64, size=21, corrupt=None):
    key = "url" if version == 4 else "conda"
    pixi = {
        "version": version,
        "packages": [
            {key: JULIA, "sha256": "b" * 64, "size": 42},
            {key: extra, "sha256": digest, "size": size},
        ],
        "environments": {
            "default": {"packages": {"linux-64": [{"conda": JULIA}, {"conda": extra}, {"pypi": "wheel"}]}},
            "minimal": {"packages": {"linux-64": [{"conda": JULIA}]}},
            "other": {"packages": {"linux-64": [{"conda": extra}], "osx-64": [{"conda": JULIA}]}},
        },
    }
    files = {
        "docs/Project.toml": f'[deps]\nExample_jll = "{UUID}"'.encode(),
        "docs/Manifest.toml": f'''
[[deps.Example_jll]]
uuid = "{UUID}"
version = "1.0.0+2"
git-tree-sha1 = "{TREE}"
[[deps.Embedded_jll]]
[[deps.User]]
deps = ["Example_jll"]
version = "1.2.3"
'''.encode(),
        "pixi.lock": json.dumps(pixi).encode(),
    }
    blobs = {
        path: hashlib.sha1(f"blob {len(blob)}\0".encode() + blob).hexdigest()
        for path, blob in files.items()
    }
    commit = "c" * 40
    if corrupt:
        files[corrupt] += b" "
    base = f"https://raw.githubusercontent.com/org/repo/{commit}/"
    return locks({"org/repo": {"commit": commit, "files": blobs}}, lambda url: files[url.removeprefix(base)])


class ProjectLocks(unittest.TestCase):
    def test_callers_and_locked_builds_are_scoped_to_their_project_and_environment(self):
        for version in (4, 7):
            with self.subTest(version=version):
                result = read(version)
                project = result["projects"]["org/repo"]
                self.assertEqual(project["bundled"], ["Embedded_jll"])
                self.assertEqual(project["jlls"], {
                    TREE: [{"name": "Project.toml"}, {"name": "User", "version": "1.2.3"}]
                })
                self.assertEqual(result["packages"][TREE]["version"], "1.0.0+2")
                self.assertEqual(project["environments"], {
                    "default": ["a" * 64, "b" * 64], "minimal": ["b" * 64],
                })
                self.assertEqual(result["builds"]["a" * 64], {
                    "name": "data-files", "version": "2.0", "build": "h0_0", "url": EXTRA,
                    "channel": "conda-forge", "subdir": "noarch", "size": 21, "sha256": "a" * 64,
                })

    def test_every_blob_is_pinned(self):
        for path in ("docs/Manifest.toml", "docs/Project.toml", "pixi.lock"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "Git blob mismatch"):
                read(corrupt=path)

    def test_invalid_or_conflicting_locked_builds_stop_collection(self):
        for change in ({"extra": EXTRA.replace("conda.anaconda.org", "example.org")},
                       {"digest": "bad"}, {"digest": "b" * 64}, {"size": 0}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                read(**change)
