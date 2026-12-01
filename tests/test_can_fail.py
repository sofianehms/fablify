import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts.fablify import can_fail, gitutil
from scripts.fablify.config import load_config
from tests.helpers.hookrun import ROOT
from tests.helpers.toyrepo import ToyRepo


class TargetedCommandTests(unittest.TestCase):
    def test_supported_commands(self):
        for command, override, files, expected in [
            ("python -m unittest -q", None, ["tests/test_calc.py"],
             ["python", "-m", "unittest", "-q", "tests.test_calc"]),
            ("python -m pytest -q", None, ["tests/test_calc.py"],
             ["python", "-m", "pytest", "-q", "tests/test_calc.py"]),
            ("pytest -q", None, ["tests/test_calc.py"],
             ["pytest", "-q", "tests/test_calc.py"]),
            ("npx vitest run", None, ["tests/a.test.js"],
             ["npx", "vitest", "run", "tests/a.test.js"]),
            ("npx jest", None, ["tests/a.test.js"],
             ["npx", "jest", "tests/a.test.js"]),
            ("npm test", None, ["tests/a.test.js"],
             ["npm", "test", "--", "tests/a.test.js"]),
            ("./run-tests.sh", "runner '{modules}'", ["tests/test_calc.py"],
             ["runner", "tests.test_calc"]),
            (None, "runner {files}", ["test one.py", "test;two.py"],
             ["runner", "test one.py", "test;two.py"]),
            ("./run-tests.sh", None, ["tests/test_calc.py"], None),
        ]:
            with self.subTest(command=command, override=override):
                cfg = {"test_cmd": command, "can_fail": {"run_cmd": override}}
                self.assertEqual(can_fail.targeted_command(cfg, files), expected)


class CanFailTests(unittest.TestCase):
    def setUp(self):
        self.repo = ToyRepo(self)
        self.repo.write("calc.py", "def zero():\n    return 0\n")
        self.repo.write("tests/__init__.py", "")
        self.base = self.repo.commit()
        self.repo.configure("python3 -m unittest")
        self.temps = self.repo.root / "temp"
        self.temps.mkdir()
        self.addCleanup(self.assert_clean)
        tempdir = patch.object(tempfile, "tempdir", str(self.temps))
        tempdir.start()
        self.addCleanup(tempdir.stop)

    def assert_clean(self):
        worktrees = self.repo.git("worktree", "list", "--porcelain").splitlines()
        self.assertEqual([line for line in worktrees if line.startswith("worktree ")],
                         [f"worktree {self.repo.root}"])
        self.assertEqual(list(self.temps.glob("fablify-canfail-*")), [])

    def write_test(self, code, name="tests/test_calc.py"):
        self.repo.write(name, f"import unittest\nimport calc\n\n"
                              f"class CalcTests(unittest.TestCase):\n"
                              f"    def test_calc(self):\n        {code}\n")

    def change_code(self):
        self.repo.write("calc.py", "def zero():\n    return 0\n\ndef one():\n    return 1\n")

    def analyze(self, seconds=5):
        cfg, _ = load_config(self.repo.root)
        changed = gitutil.changed_files(self.repo.root, self.base)
        return can_fail.analyze(self.repo.root, self.base, changed, cfg,
                                time.monotonic() + seconds)

    def test_passing_test_is_suspicious(self):
        self.change_code()
        self.write_test("self.assertTrue(True)")
        self.assertEqual(self.analyze()["files"], {"tests/test_calc.py": "suspicious"})

    def test_new_function_test_can_fail(self):
        self.change_code()
        self.write_test("self.assertEqual(calc.one(), 1)")
        self.write_test("self.assertTrue(True)", "tests/test_empty.py")
        self.assertEqual(self.analyze()["files"], {
            "tests/test_calc.py": "can_fail",
            "tests/test_empty.py": "suspicious",
        })

    def test_only_tests_and_non_code_changes_are_skipped(self):
        self.write_test("self.assertEqual(calc.zero(), 0)")
        self.base = self.repo.commit()
        self.write_test("self.assertTrue(True)")
        for file in ("readme.md", "notes.txt", "settings.json", ".fablify/internal.py"):
            self.repo.write(file, "")
        self.assertEqual(self.analyze(), {
            "status": "skipped", "reason": "no production files changed",
        })

    def test_no_tests_are_skipped(self):
        self.change_code()
        self.assertEqual(self.analyze(), {
            "status": "skipped", "reason": "no test files changed",
        })

    def test_unsupported_command_is_skipped(self):
        self.change_code()
        self.write_test("self.assertTrue(True)")
        self.repo.configure("./run-tests.sh")
        self.assertEqual(self.analyze(), {
            "status": "skipped",
            "reason": "cannot target single test files; set can_fail.run_cmd",
        })

    def test_deadline_is_respected(self):
        self.change_code()
        self.write_test("import time\n        time.sleep(10)")
        start = time.monotonic()
        with patch.object(can_fail.proc, "run", wraps=can_fail.proc.run) as run:
            self.assertEqual(self.analyze(seconds=1)["files"], {"tests/test_calc.py": "unknown"})
        self.assertLess(time.monotonic() - start, 3)
        replay_calls = [call for call in run.call_args_list if call.args[0][0] == "python3"]
        self.assertEqual(len(replay_calls), 1)
        self.assertGreater(replay_calls[0].kwargs["timeout_s"], 0)
        self.assertLessEqual(replay_calls[0].kwargs["timeout_s"], 1)

    def test_launch_error_is_unknown(self):
        self.change_code()
        self.write_test("self.assertTrue(True)")
        self.repo.write(".fablify/config.json", json.dumps({
            "can_fail": {"run_cmd": "./missing-runner {files}"},
        }))
        self.assertEqual(self.analyze()["files"], {"tests/test_calc.py": "unknown"})

    def test_exception_still_cleans_up_worktree(self):
        self.change_code()
        self.write_test("self.assertTrue(True)")

        def fail_after_checkout(worktree, *_):
            self.assertTrue(Path(worktree, "calc.py").exists())
            raise RuntimeError("interrupted")

        with patch.object(can_fail, "_replay", side_effect=fail_after_checkout):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                self.analyze()

    def test_node_modules_is_linked(self):
        self.repo.write("node_modules/example/base.js", "")
        self.base = self.repo.commit()
        self.change_code()
        self.repo.write("node_modules/example/index.js", "")
        self.write_test("from pathlib import Path\n"
                        "        self.assertTrue(Path('node_modules').is_symlink())\n"
                        "        self.assertTrue(Path('node_modules/example/index.js').is_file())")
        self.assertEqual(self.analyze()["files"], {"tests/test_calc.py": "suspicious"})

    def test_launcher_prints_json(self):
        self.change_code()
        self.write_test("self.assertTrue(True)")
        result = subprocess.run(
            [str(ROOT / "scripts/fablify-run"), "can_fail", "--base", self.base],
            cwd=self.repo.root,
            env={"TMPDIR": str(self.temps), "PATH": os.environ.get("PATH", os.defpath)},
            capture_output=True, text=True, timeout=5, check=True,
        )
        self.assertEqual(json.loads(result.stdout), {
            "status": "completed", "files": {"tests/test_calc.py": "suspicious"},
        })
