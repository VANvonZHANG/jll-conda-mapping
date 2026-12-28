import unittest
from unittest.mock import patch
from urllib.request import Request

from jsonschema import ValidationError

from mapping.julia import read_tree
from mapping.project_julia import ReleaseRedirect, declarations
from test_tree import ARTIFACTS, ENTRY, PROJECT, UUID, WRAPPER, package


URL = "https://github.com/JuliaBinaryWrappers/Demo_jll.jl/releases/download/Demo-v1.2.3+0/demo.tar.gz"
DOWNLOAD = f'[[Demo.download]]\nurl = "{URL}"\nsha256 = "{"f" * 64}"\n'


def source(artifacts):
    return package({
        "Project.toml": PROJECT,
        "Artifacts.toml": artifacts,
        WRAPPER: '''JLLWrappers.@declare_executable_product(demo)
JLLWrappers.@init_executable_product(demo, "bin/demo",)
''',
    })


class Redirects(unittest.TestCase):
    def test_only_github_release_assets_receive_head(self):
        request = Request(URL, method="HEAD")
        redirect = ReleaseRedirect().redirect_request
        asset = "https://release-assets.githubusercontent.com/asset?id=123"
        follow = redirect(request, None, 302, "", {}, asset)
        self.assertEqual((follow.get_method(), follow.full_url), ("HEAD", asset))
        self.assertIsNone(redirect(request, None, 302, "", {}, "https://example.org/asset"))


@patch("mapping.project_julia.build_opener")
class ProjectDeclarations(unittest.TestCase):
    def inspect(self, artifacts):
        tree = ENTRY["source_tree"]
        packages = {tree: {**ENTRY, "uuid": UUID}}
        return declarations(packages, lambda url: source(artifacts))[tree]

    def test_invalid_source_cannot_be_staged_as_an_unchecked_variant(self, opener):
        packages = {ENTRY["source_tree"]: {**ENTRY, "uuid": UUID}}
        wrong = package({"Project.toml": PROJECT.replace("Demo_jll", "Other_jll")})
        for payload in (b"corrupt", wrong):
            with self.assertRaises(ValueError):
                declarations(packages, lambda url: payload)
        with self.assertRaises(ValidationError):
            self.inspect(ARTIFACTS.replace("b" * 40, "invalid") + DOWNLOAD)
        opener.assert_not_called()

    def test_only_selected_archive_contributes_a_size(self, opener):
        response = opener.return_value.open.return_value.__enter__.return_value
        response.status = 200
        response.headers = {"Content-Length": "17"}
        other = (ARTIFACTS + DOWNLOAD).replace("glibc", "musl").replace("demo.tar", "other.tar")
        artifacts = other + ARTIFACTS + DOWNLOAD
        jll = self.inspect(artifacts)
        self.assertEqual(jll.pop("archive"), {"url": URL, "sha256": "f" * 64, "bytes": 17})
        self.assertEqual(jll, read_tree(UUID, ENTRY, lambda url: source(artifacts)))
        request, = opener.return_value.open.call_args.args
        self.assertEqual((request.get_method(), request.full_url), ("HEAD", URL))
        response.read.assert_not_called()

    def test_missing_size_keeps_products(self, opener):
        response = opener.return_value.open.return_value.__enter__.return_value
        response.status = 200
        response.headers = {}
        jll = self.inspect(ARTIFACTS + DOWNLOAD)
        self.assertIsNone(jll["archive"]["bytes"])
        self.assertEqual(jll["products"][0]["path"], "bin/demo")

    def test_head_timeout_leaves_size_unknown(self, opener):
        opener.return_value.open.side_effect = TimeoutError
        with patch("mapping.project_julia.time.sleep"):
            jll = self.inspect(ARTIFACTS + DOWNLOAD)
        self.assertIsNone(jll["archive"]["bytes"])
        self.assertEqual(opener.return_value.open.call_count, 3)

    def test_no_requests_for_variant_or_untrusted_source(self, opener):
        variant = self.inspect(ARTIFACTS + 'mpi = "mpich"\n' + DOWNLOAD)
        self.assertIn("mpi", variant["unresolved"])
        self.assertNotIn("archive", variant)
        for replacement in ["https://example.org/x", URL.replace("Demo_jll", "Other_jll")]:
            self.assertNotIn("archive", self.inspect(ARTIFACTS + DOWNLOAD.replace(URL, replacement)))
        opener.assert_not_called()
