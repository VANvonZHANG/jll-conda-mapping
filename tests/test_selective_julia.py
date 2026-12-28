import hashlib
import json
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from mapping.selective_julia import fetch_source, selective
from test_project_julia import DOWNLOAD
from test_tree import ARTIFACTS, ENTRY, PROJECT, UUID, WRAPPER

PIN = {**ENTRY, "uuid": UUID}
TREE_URL = f"https://api.github.com/repos/JuliaBinaryWrappers/Demo_jll.jl/git/trees/{ENTRY['source_tree']}?recursive=1"
BASE = "https://raw.githubusercontent.com/JuliaBinaryWrappers/Demo_jll.jl/Demo-v1.2.3/"
MANIFEST = f'''name = "Demo"
version = "1.2.3"
format_version = "1.0"
[[builds]]
platform = "x86_64-linux-gnu"
artifact.treehash = "sha1:{'b' * 40}"
[[builds.products]]
type = "file"
name = "header"
path = "include/demo.h"
'''
FILES = {
    "Project.toml": PROJECT,
    "Artifacts.toml": ARTIFACTS + DOWNLOAD,
    WRAPPER: '''JLLWrappers.@declare_executable_product(demo)
JLLWrappers.@init_executable_product(demo, "bin/demo",)
''',
    "src/other.jl": 'error("Never read this file")',
}


def responses(files=FILES):
    items, remote = [], {}
    for path, content in files.items():
        data = content.encode()
        digest = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        items.append({"path": path, "sha": digest, "size": len(data), "type": "blob", "mode": "100644"})
        remote[BASE + path] = data
    remote[TREE_URL] = json.dumps({"sha": PIN["source_tree"], "truncated": False, "tree": items}).encode()
    return remote


class SelectiveDeclarations(unittest.TestCase):
    def test_wrapper_and_manifest_are_mutually_exclusive(self):
        for path, files, name in [(WRAPPER, FILES, "demo"),
                                  ("JLL.toml", {**FILES, "JLL.toml": MANIFEST}, "header")]:
            with self.subTest(path=path):
                remote, requests = responses(files), []

                def fetch(url):
                    requests.append(url)
                    return remote[url]

                result = selective(PIN, fetch, sizes=False)
                paths = ["Project.toml", "Artifacts.toml", path]
                self.assertEqual(requests, [TREE_URL, *(BASE + key for key in paths)])
                self.assertEqual(result["jll"]["products"][0]["name"], name)
                self.assertNotIn("archive", result["jll"])
                ids = {i["path"]: i["sha"] for i in json.loads(remote[TREE_URL])["tree"]}
                self.assertEqual(result["provenance"], {
                    "tree_url": TREE_URL, "raw_base": BASE, "files": {key: ids[key] for key in paths},
                })

    @patch("mapping.project_julia._archive_size", return_value=123)
    def test_header_lookup_only_for_selected_artifacts(self, size):
        jll = selective(PIN, responses().__getitem__)["jll"]
        self.assertEqual(jll["archive"]["bytes"], 123)
        variant = {"Project.toml": PROJECT, "Artifacts.toml": ARTIFACTS + 'mpi = "mpich"\n' + DOWNLOAD}
        unresolved = selective(PIN, responses(variant).__getitem__)
        self.assertIn("mpi", unresolved["jll"]["unresolved"])
        self.assertEqual(set(unresolved["provenance"]["files"]), set(variant))
        size.assert_called_once_with(jll["archive"]["url"])

    def test_absent_tag_can_use_only_the_pinned_blob(self):
        remote = responses()
        file = "Project.toml"
        digest = json.loads(remote[TREE_URL])["tree"][0]["sha"]
        blob = TREE_URL.split("trees/")[0] + "blobs/" + digest
        remote[blob] = remote.pop(BASE + file)

        def fetch(url):
            if url == BASE + file:
                raise HTTPError(url, 404, "Not found", {}, None)
            return remote[url]

        result = selective(PIN, fetch, sizes=False)
        self.assertEqual(result["provenance"]["blobs"], {file: blob})
        remote[blob] += b" "
        self.assertIn("mismatch", selective(PIN, fetch)["reason"])

    def test_tree_and_project_identity_are_required(self):
        for changes in ({"truncated": True}, {"sha": "d" * 40}):
            remote = responses()
            tree = json.loads(remote[TREE_URL])
            remote[TREE_URL] = json.dumps({**tree, **changes}).encode()
            self.assertIn("reason", selective(PIN, remote.__getitem__, sizes=False))
        for field in ("name", "uuid", "version"):
            files = {**FILES, "Project.toml": PROJECT.replace(PIN[field], "other")}
            self.assertIn("reason", selective(PIN, responses(files).__getitem__, sizes=False))

    def test_missing_or_replaced_declarations_cannot_fall_back_to_an_archive(self):
        missing = {path: data for path, data in FILES.items() if path != WRAPPER}
        replaced = responses({**FILES, "JLL.toml": MANIFEST})
        replaced[BASE + "JLL.toml"] = MANIFEST.replace("header", "foobar").encode()
        linked = responses()
        tree = json.loads(linked[TREE_URL])
        tree["tree"][0]["mode"] = "120000"
        linked[TREE_URL] = json.dumps(tree).encode()
        for remote in (responses(missing), replaced, linked):
            def fetch(url):
                self.assertIn(url, remote)
                return remote[url]

            self.assertIn("reason", selective(PIN, fetch, sizes=False))

    @patch("mapping.selective_julia.build_opener")
    def test_token_stays_on_the_api_request_and_responses_are_bounded(self, opener):
        response = opener.return_value.open.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b"ok"
        with patch.dict(os.environ, GITHUB_TOKEN="example"):
            fetch_source(TREE_URL)
            fetch_source(BASE + "Project.toml")
        api, raw = [call.args[0] for call in opener.return_value.open.call_args_list]
        self.assertEqual(api.get_header("Authorization"), "Bearer example")
        self.assertNotIn("Authorization", api.headers)
        self.assertFalse(raw.has_header("Authorization"))
        with patch("mapping.selective_julia.MAX_BYTES", 1):
            self.assertIn("size limit", selective(PIN)["reason"])
        response.read.assert_called_with(2)
        redirect = opener.call_args.args[0]
        self.assertIsNone(redirect.redirect_request(api, None, 302, "", {}, "https://example.org"))

    def test_network_failure_does_not_disclose_request_details(self):
        def fail(url):
            raise OSError("sensitive text")

        result = selective(PIN, fail)
        self.assertIn("reason", result)
        self.assertNotIn("sensitive", result["reason"])
