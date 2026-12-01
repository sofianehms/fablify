import json
import os
import subprocess
import time
import unittest

from tests.helpers.hookrun import ROOT, run_launcher
from tests.helpers.toyrepo import ToyRepo


class TddTests(unittest.TestCase):
    def setUp(self):
        self.repo = ToyRepo(self)
        self.record = self.repo.root / ".fablify/state/tdd.json"
        self.repo.write("tests/__init__.py", "")
        self.repo.write("src/__init__.py", "")
        self.repo.write("src/calc.py", "def add(a, b):\n    return abs(a - b)\n")
        self.repo.write("tests/test_calc.py", """\
import unittest
from src.calc import add


class CalcTests(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 1), 3)
""")
        self.configure(tdd={"strict": True})

    def configure(self, **settings):
        self.repo.write(".fablify/config.json", json.dumps({
            "test_cmd": "python3 -m unittest",
            **settings,
        }))

    def tdd(self, *args, cwd=None):
        run = subprocess.run(
            [str(ROOT / "scripts/fablify-run"), "tdd", *args],
            cwd=cwd or self.repo.root, text=True, capture_output=True,
            env={**os.environ, "FABLIFY_NO_NETWORK": "1"}, timeout=5,
        )
        self.assertEqual(run.stderr, "")
        return run

    def edit(self, file="src/calc.py", session="first-session", **changes):
        event = {
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "cwd": str(self.repo.root),
            "tool_name": "Edit",
            "tool_input": {"file_path": file, "new_string": "return a + b"},
            **changes,
        }
        run = run_launcher("pre_edit", event, cwd=self.repo.root)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        return json.loads(run.stdout)["hookSpecificOutput"] if run.stdout else None

    def assert_ask(self, response, reason):
        self.assertEqual(response, {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": reason,
        })

    def fix_calc(self):
        # A different source size invalidates bytecode even within the same second.
        self.repo.write("src/calc.py", "def add(a, b):\n    return a + b\n")

    def test_red_records_targeted_failure_and_allows_edit_in_another_process(self):
        self.assert_ask(self.edit(), "no failing test in the last 15 min")
        start = time.time()
        run = self.tdd("red", "tests/test_calc.py", cwd=self.repo.root / "tests")
        self.assertEqual(run.returncode, 0, run.stdout)
        self.assertIn("<<<FABLIFY_OUTPUT test output\n", run.stdout)
        self.assertIn("AssertionError: 1 != 3", run.stdout)
        self.assertIn("\nFABLIFY_OUTPUT>>>", run.stdout)
        record = json.loads(self.record.read_text())
        self.assertEqual(set(record), {"red_at", "files"})
        self.assertEqual(record["files"], ["tests/test_calc.py"])
        self.assertGreaterEqual(record["red_at"], start)
        self.assertIsNone(self.edit(session="second-session"))
        self.assertIn("A recent failing test is recorded.", self.tdd("status").stdout)

    def test_passing_red_says_so_and_records_nothing(self):
        self.fix_calc()
        run = self.tdd("red", "tests/test_calc.py")
        self.assertEqual(run.returncode, 1)
        self.assertIn("Tests passed. No red state recorded.", run.stdout)
        self.assertFalse(self.record.exists())

    def test_only_successful_green_clears_red(self):
        run = self.tdd("red")
        self.assertEqual(run.returncode, 0, run.stdout)
        record = self.record.read_text()
        self.assertEqual(json.loads(record)["files"], [])
        self.assertEqual(self.tdd("green").returncode, 1)
        self.assertEqual(self.record.read_text(), record)
        self.fix_calc()
        self.assertEqual(self.tdd("red").returncode, 1)
        self.assertEqual(self.record.read_text(), record)
        self.assertEqual(self.tdd("green").returncode, 0)
        self.assertFalse(self.record.exists())
        self.assertIn("No recent failing test is recorded.", self.tdd("status").stdout)
        self.assert_ask(self.edit(), "no failing test in the last 15 min")

    def test_test_file_is_exempt(self):
        self.assertIsNone(self.edit("tests/test_calc.py"))
        self.configure(tdd={"strict": True}, can_fail={"test_globs": ["checks/**"]})
        self.assertIsNone(self.edit("checks/calc.py"))
        self.assert_ask(self.edit("tests/test_calc.py"), "no failing test in the last 15 min")

    def test_strict_mode_is_disabled_by_default(self):
        self.configure()
        self.assertIsNone(self.edit())
        self.configure(tdd={"strict": False})
        self.assertIsNone(self.edit())

    def test_expired_red_prompts_again(self):
        self.configure(tdd={"strict": True, "red_window_s": 120})
        self.repo.write(".fablify/state/tdd.json", json.dumps({
            "red_at": time.time() - 121, "files": ["tests/test_calc.py"],
        }))
        self.assert_ask(self.edit(), "no failing test in the last 2 min")

    def test_read_guard_and_strict_mode_share_one_prompt(self):
        self.configure(tdd={"strict": True}, read_guard="ask")
        for tool, data in (
            ("Write", {"content": "from .helper import value"}),
            ("MultiEdit", {"edits": [{"new_string": "from .helper import value"}]}),
        ):
            with self.subTest(tool=tool):
                response = self.edit(session=tool, tool_name=tool, tool_input={
                    "file_path": "src/calc.py", **data,
                })
                self.assert_ask(response, "no failing test in the last 15 min\n"
                                "src/helper.py: not found (invented?)")

    def test_missing_command_does_not_record_red(self):
        self.configure(can_fail={"run_cmd": "missing-test-runner {files}"})
        run = self.tdd("red", "tests/test_calc.py")
        self.assertEqual(run.returncode, 2)
        self.assertIn("Test command could not start.", run.stdout)
        self.assertFalse(self.record.exists())
