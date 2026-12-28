"""Exercise publication against private, disposable Git repositories."""

import os
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import chdir
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from mapping.commit import publish


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


class PublicationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(root), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ALLOW_PROTOCOL": "file", "GIT_AUTHOR_NAME": "Test", "GIT_COMMITTER_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.org", "GIT_COMMITTER_EMAIL": "test@example.org",
        }, clear=True))
        self.remote = root / "remote.git"
        self.stage = root / "stage"
        checkout = root / "checkout"
        checkout.mkdir()
        self.enterContext(chdir(checkout))
        git("init", "-q", "-b", "main")
        git("init", "-q", "--bare", "-b", "main", self.remote)
        git("remote", "add", "origin", self.remote)
        self.files = {name: b"{}\n" for name in (
            "data/general.json", "data/scans.json", "data/channel.json", "mappings/v1/index.json",
            "mappings/v1/coverage.json", "mappings/v1/conda-forge.json", "mappings/v1/conda-forge/a.json",
        )}
        for name, body in self.files.items():
            Path(name).parent.mkdir(exist_ok=True, parents=True)
            Path(name).write_bytes(body)
        Path("rules.json").write_text("protected")
        git("add", ".")
        git("commit", "-qm", "Initial snapshot")
        git("push", "-q", "origin", "main")
        self.base = git("rev-parse", "HEAD")
        self.verify = self.enterContext(patch("mapping.commit.verify_stage", return_value=self.files))

    def upstream(self, *args):
        return git("--git-dir", self.remote, *args)

    def test_only_changed_snapshots_publish_one_complete_revision(self):
        self.assertIsNone(publish(self.stage, self.base))
        self.verify.assert_called_once_with(self.stage)
        self.assertEqual(self.upstream("rev-parse", "main"), self.base)
        del self.files["mappings/v1/conda-forge/a.json"]
        self.files["mappings/v1/conda-forge/0.json"] = b'{"new": true}\n'
        self.files["data/scans.json"] = b'{"scans": {}}\n'
        Path("rules.json").write_text("staged")
        git("add", "rules.json")
        Path("rules.json").write_text("unstaged")
        index = Path(".git/index").read_bytes()
        result = publish(self.stage, self.base)
        self.assertEqual(self.upstream("rev-parse", "main"), result)
        self.assertEqual(self.upstream("rev-list", "--parents", "-1", "main"), f"{result} {self.base}")
        paths = self.upstream("ls-tree", "-r", "--name-only", "main").splitlines()
        self.assertEqual(set(paths), self.files.keys() | {"rules.json"})
        for name, body in self.files.items():
            self.assertEqual(self.upstream("show", f"main:{name}"), body.decode().strip())
        self.assertEqual(self.upstream("show", "main:rules.json"), "protected")
        self.assertEqual(git("rev-parse", "HEAD"), self.base)
        self.assertEqual(Path(".git/index").read_bytes(), index)
        self.assertEqual(Path("rules.json").read_text(), "unstaged")
        self.assertEqual(Path("data/scans.json").read_bytes(), b"{}\n")
        git("switch", "-q", "--detach", result)
        self.assertIsNone(publish(self.stage, result))
        self.assertEqual(self.upstream("rev-parse", "main"), result)

    def test_rejects_corruption_and_paths_outside_the_snapshot(self):
        self.verify.side_effect = ValueError("invalid snapshot")
        with self.assertRaisesRegex(ValueError, "invalid snapshot"):
            publish(self.stage, self.base)
        self.verify.side_effect = None
        for name in ("rules.json", "data/builds.json", ".github/workflows/ci.yml",
                     "mappings/v1/conda-forge/../rules.json", "mappings/v1/conda-forge/00.json"):
            self.verify.return_value = {**self.files, name: b"{}"}
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "paths"):
                publish(self.stage, self.base)
        del self.files["data/channel.json"]
        self.verify.return_value = self.files
        with self.assertRaisesRegex(ValueError, "paths"):
            publish(self.stage, self.base)
        self.assertEqual(self.upstream("rev-parse", "main"), self.base)

    def test_rejects_stale_checkout_and_stale_remote(self):
        with self.assertRaisesRegex(ValueError, "Checkout"):
            publish(self.stage, "HEAD")
        self.verify.assert_not_called()
        self.files["data/scans.json"] = b'{"revision": 1}'
        winner = publish(self.stage, self.base)
        self.files["data/scans.json"] = b'{"revision": 2}'
        with self.assertRaisesRegex(ValueError, "Remote main"):
            publish(self.stage, self.base)
        self.assertEqual(self.upstream("rev-parse", "main"), winner)

    def test_competing_publications_cannot_overwrite_the_winner(self):
        ready = Barrier(2)

        def verify(directory):
            ready.wait(timeout=10)
            return {**self.files, "data/general.json": directory.name.encode()}

        def attempt(name):
            try:
                return publish(self.stage / name, self.base)
            except (ValueError, subprocess.CalledProcessError):
                return None

        self.verify.side_effect = verify
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(attempt, ("first", "second")))
        self.assertEqual(results.count(None), 1)
        self.assertIn(self.upstream("rev-parse", "main"), results)
        self.assertEqual(self.upstream("rev-parse", "main^"), self.base)
