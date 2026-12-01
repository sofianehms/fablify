import os
import unittest

from scripts.fablify import gitutil
from tests.helpers.toyrepo import ToyRepo


class GitUtilTests(unittest.TestCase):
    def setUp(self):
        self.repo = ToyRepo(self)
        self.repo.write("tracked.txt", "original")
        self.repo.write(".gitignore", "ignored.txt\n")
        self.repo.write(".fablify/tracked.txt", "original")
        self.base = self.repo.commit()

    def fingerprint(self):
        return gitutil.fingerprint(self.repo.root)

    def test_toplevel_head_and_stability(self):
        self.assertEqual(gitutil.toplevel(self.repo.root / ".fablify"), self.repo.root)
        self.assertEqual(gitutil.head(self.repo.root), self.base)
        self.assertEqual(self.fingerprint(), self.fingerprint())

    def test_tracks_worktree_changes_and_head(self):
        clean = self.fingerprint()
        self.repo.write("tracked.txt", "modified")
        modified = self.fingerprint()
        self.assertNotEqual(clean, modified)
        self.repo.write("untracked\nfile.txt", "one")
        untracked = self.fingerprint()
        self.assertNotEqual(modified, untracked)
        self.repo.write("untracked\nfile.txt", "two")
        self.assertNotEqual(untracked, self.fingerprint())
        self.repo.commit()
        self.assertNotEqual(clean, self.fingerprint())

    def test_excludes_ignored_and_fablify_files(self):
        before = self.fingerprint()
        self.repo.write(".fablify/tracked.txt", "modified")
        self.repo.configure("python -m unittest")
        self.repo.write("ignored.txt", "ignored")
        self.assertEqual(before, self.fingerprint())

    def test_large_untracked_file_uses_size_and_date(self):
        path = self.repo.write("large.txt", "a" * (1024 * 1024 + 1))
        info = path.stat()
        before = self.fingerprint()
        self.repo.write(path.name, "b" * info.st_size)
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertEqual(before, self.fingerprint())
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000_000))
        self.assertNotEqual(before, self.fingerprint())

    def test_diff_includes_changes_beyond_process_output_limit(self):
        self.repo.write("tracked.txt", "a\n" + "b" * (1024 * 1024 + 100))
        before = self.fingerprint()
        self.repo.write("tracked.txt", "c\n" + "b" * (1024 * 1024 + 100))
        self.assertNotEqual(before, self.fingerprint())

    def test_changed_files_includes_committed_staged_and_untracked_paths(self):
        self.repo.write("committed.txt", "new")
        self.repo.commit()
        self.repo.write("staged.txt", "new")
        self.repo.git("add", "staged.txt")
        self.repo.write("tracked.txt", "modified")
        self.repo.write("untracked.txt", "new")
        self.repo.write(".fablify/tracked.txt", "modified")
        self.repo.write("ignored.txt", "ignored")
        self.assertEqual(gitutil.changed_files(self.repo.root, self.base), [
            "committed.txt", "staged.txt", "tracked.txt", "untracked.txt",
        ])

    def test_unborn_branch(self):
        repo = ToyRepo(self)
        repo.write("added.txt", "staged")
        repo.git("add", "added.txt")
        self.assertEqual(gitutil.head(repo.root), "")
        self.assertEqual(gitutil.changed_files(repo.root, ""), ["added.txt"])
        self.assertEqual(len(gitutil.fingerprint(repo.root)), 64)
