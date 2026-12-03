import json
from pathlib import Path
import shlex
import sys
import unittest

from scripts.fablify import proc
from tests.helpers.hookrun import ROOT
from tests.helpers.toyrepo import ToyRepo


class BestOfTests(unittest.TestCase):
    def setUp(self):
        self.repo = ToyRepo(self)
        self.repo.write("value.txt", "base\n")
        self.repo.write("remove.txt", "obsolete\n")
        self.repo.write("verify.py", 'from pathlib import Path\n'
                        'raise SystemExit(Path("value.txt").read_text() != "green\\n")\n')
        self.repo.commit()
        self.repo.write(".git/info/exclude", ".fablify/\n")
        self.registry = self.repo.root / ".fablify/state/best-of.json"
        self.addCleanup(self.cleanup_run)

    def cleanup_run(self):
        if self.registry.exists():
            self.run_best_of("cleanup")

    def configure(self, **overrides):
        self.repo.write(".fablify/config.json", json.dumps({
            "profile": "balanced",
            "test_cmd": shlex.quote(sys.executable) + " -B verify.py",
            **overrides,
        }))

    def run_best_of(self, *args, ok=True):
        result = proc.run([ROOT / "scripts/fablify-run", "best_of", *map(str, args)],
                          cwd=self.repo.root, timeout_s=10)
        self.assertEqual(result.code, 0 if ok else 1, result.output)
        report = json.loads(result.output)
        self.assertIs(report["ok"], ok)
        return report

    def worktree(self, name):
        path = self.repo.root / ".git" / name
        self.repo.git("worktree", "add", "--detach", str(path), "HEAD")
        return path

    def test_requires_test_command(self):
        self.configure(test_cmd=None)
        result = self.run_best_of("preflight", ok=False)
        self.assertIn("test_cmd", result["reason"])
        self.assertFalse(self.registry.exists())

    def test_profile_defaults_and_caps(self):
        for config, options, expected in (
            ({}, (), 2),
            ({"profile": "max"}, (), 3),
            ({"best_of": {"max_n": 9}}, ("--n", 5), 3),
            ({"best_of": {"max_n": 1}}, ("--n", 5), 1),
        ):
            with self.subTest(config=config, options=options):
                self.configure(**config)
                result = self.run_best_of("preflight", *options)
                self.assertEqual(result["n"], expected)
                run = json.loads(self.registry.read_text())
                self.assertEqual(run["run_id"], result["run_id"])
                self.assertEqual(run["base_head"], self.repo.git("rev-parse", "HEAD"))
                self.run_best_of("cleanup")

    def test_refuses_lean_and_dirty_tree(self):
        self.configure(profile="lean")
        self.assertIn("disabled", self.run_best_of("preflight", ok=False)["reason"])
        self.configure()
        self.repo.write("dirty.txt", "untracked\n")
        self.assertIn("uncommitted", self.run_best_of("preflight", ok=False)["reason"])

    def test_rejects_unknown_primary_and_wrong_base_worktrees(self):
        self.configure()
        self.run_best_of("preflight")
        for path in (ToyRepo(self).root, self.repo.root):
            self.assertIn("registered worktree",
                          self.run_best_of("register", 1, path, ok=False)["reason"])
        self.repo.write("value.txt", "new base\n")
        self.repo.commit()
        path = self.worktree("wrong-base")
        self.assertIn("base commit", self.run_best_of("register", 1, path, ok=False)["reason"])
        self.repo.git("worktree", "remove", str(path))

    def test_check_runs_tests_despite_reported_success(self):
        self.configure()
        self.run_best_of("preflight")
        path = self.worktree("red-candidate")
        claimed = {"candidate": 1, "worktree": str(path),
                   "tests_exit_code": 0, "summary": "Passed"}
        self.run_best_of("register", claimed["candidate"], path)
        report = self.run_best_of("check", 1, ok=False)
        self.assertEqual(report["status"], "red")
        self.assertEqual(report["tests_exit_code"], 1)
        self.assertEqual(json.loads(self.registry.read_text())["candidates"][0]["status"], "red")
        self.run_best_of("apply", 1, ok=False)

    def green_candidate(self):
        self.configure()
        self.run_best_of("preflight")
        path = self.worktree("green-candidate")
        self.run_best_of("register", 1, path)
        (path / "value.txt").write_text("green\n")
        (path / "remove.txt").unlink()
        (path / "new.bin").write_bytes(b"\x00\xff")
        self.assertEqual(self.run_best_of("check", 1)["status"], "green")
        return path

    def test_apply_carries_exact_patch_and_cleanup_removes_worktree(self):
        self.green_candidate()
        self.run_best_of("apply", 1)
        self.assertEqual(self.repo.git("status", "--short"),
                         "A  new.bin\nD  remove.txt\nM  value.txt")
        self.assertEqual((self.repo.root / "value.txt").read_text(), "green\n")
        self.assertEqual((self.repo.root / "new.bin").read_bytes(), b"\x00\xff")
        self.assertFalse((self.repo.root / "remove.txt").exists())
        self.run_best_of("cleanup")
        self.assert_cleaned()

    def test_apply_refuses_main_or_candidate_changes(self):
        path = self.green_candidate()
        self.repo.write("value.txt", "concurrent edit\n")
        self.assertIn("main worktree changed", self.run_best_of("apply", 1, ok=False)["reason"])
        self.assertEqual((self.repo.root / "value.txt").read_text(), "concurrent edit\n")
        self.repo.write("value.txt", "base\n")
        (path / "value.txt").write_text("different patch\n")
        self.assertIn("after verification", self.run_best_of("apply", 1, ok=False)["reason"])

    def test_cleanup_recovers_interrupted_run(self):
        path = self.green_candidate()
        self.run_best_of("register", 2, self.worktree("second-candidate"))
        self.assertIn("already exists", self.run_best_of("preflight", ok=False)["reason"])
        self.run_best_of("cleanup")
        self.assertFalse(path.exists())
        self.assert_cleaned()
        self.run_best_of("cleanup")

    def assert_cleaned(self):
        lines = self.repo.git("worktree", "list", "--porcelain").splitlines()
        paths = [Path(line[9:]).resolve() for line in lines if line.startswith("worktree ")]
        self.assertEqual(paths, [self.repo.root.resolve()])
        self.assertFalse(self.registry.exists())
