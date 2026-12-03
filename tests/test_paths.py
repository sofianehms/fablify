from pathlib import Path
import tempfile
import unittest

from scripts.fablify import paths
from tests.helpers.hookrun import ROOT


class PathTests(unittest.TestCase):
    def test_git_root_and_fallback(self):
        self.assertEqual(paths.project_root(ROOT / "scripts"), ROOT)
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            child = Path(directory)
            self.assertEqual(paths.project_root(child / "missing"), child / "missing")

    def test_sensitive_paths_are_refused(self):
        for path in (".env", ".env.local", "~/.ssh/id_ed25519", "~/.claude/settings.json",
                     "credentials.json"):
            with self.subTest(path=path):
                self.assertTrue(paths.is_sensitive(path))
                with self.assertRaises(PermissionError):
                    paths.read_text(path)

    def test_read_text_checks_symlinks(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            safe = Path(directory) / "safe.txt"
            safe.write_text("example", encoding="utf-8")
            self.assertEqual(paths.read_text(safe), "example")
            link = safe.with_name("link")
            link.symlink_to(safe.with_name(".env.local"))
            self.assertTrue(paths.is_sensitive(link))
            with self.assertRaises(PermissionError):
                paths.read_text(link)
