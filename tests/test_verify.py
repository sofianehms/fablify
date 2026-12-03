import json
import shlex
import sys
import unittest
from unittest.mock import patch

from scripts.fablify import proc, stop_gate
from scripts.fablify.journal import journal_path
from tests.helpers.hookrun import ROOT, run_launcher
from tests.helpers.toyrepo import ToyRepo


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.repo = ToyRepo(self)
        self.repo.write("decision.py", "ready = False\n")
        self.repo.write("test_ready.py", "import unittest\n"
                        "from decision import ready\n\n"
                        "class ReadyTests(unittest.TestCase):\n"
                        "    def test_ready_is_boolean(self):\n"
                        "        self.assertIsInstance(ready, bool)\n")
        self.base = self.repo.commit()
        self.command = shlex.join([sys.executable, "-B", "-m", "unittest"])

    def configure(self, profile, **gate):
        self.repo.write(".fablify/config.json", json.dumps({
            "profile": profile,
            "test_cmd": self.command,
            "can_fail": {"run_cmd": f"{self.command} {{modules}}"},
            "stop_gate": gate,
        }))

    def verify(self, *args):
        return proc.run(
            [ROOT / "scripts/fablify-run", "verify", *args],
            cwd=self.repo.root, timeout_s=10,
        )

    def stop(self):
        result = run_launcher("stop_gate", {"cwd": str(self.repo.root)}, cwd=self.repo.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout) if result.stdout else None

    def change_code(self):
        self.repo.write("decision.py", "ready = True\n")

    def test_text_flags_added_empty_test_against_head(self):
        self.configure("lean")
        self.change_code()
        self.repo.write("test_decision.py", "import unittest\n\n"
                        "class DecisionTests(unittest.TestCase):\n"
                        "    def test_ready(self):\n"
                        "        pass\n")

        result = self.verify("--text")

        self.assertEqual(result.code, 0, result.output)
        self.assertIn("Tests exited with code 0", result.output)
        self.assertIn("<<<FABLIFY_OUTPUT test output", result.output)
        self.assertIn("Ran 2 tests", result.output)
        self.assertIn("FABLIFY_OUTPUT>>>", result.output)
        self.assertIn("Suspect tests:\n  test_decision.py", result.output)

    def test_balanced_includes_mutation_in_verify_only(self):
        self.change_code()
        self.repo.commit()
        self.configure("balanced")
        result = self.verify("--base", self.base)

        self.assertEqual(result.code, 0, result.output)
        report = json.loads(result.output)
        self.assertEqual(report["mutation"]["score"], "0/1")
        self.assertEqual(report["surviving_mutants"], [{
            "file": "decision.py", "line": 1, "operator": "invert_boolean", "status": "survived",
        }])

        self.repo.write("decision.py", "ready = False\n")
        with patch.object(stop_gate.mutate, "analyze") as analyze:
            self.assertIsNone(stop_gate.handle({"cwd": str(self.repo.root)}))
        analyze.assert_not_called()

    def test_max_gate_warns_and_records_survivor_without_blocking(self):
        self.configure("max")
        self.change_code()

        self.assertEqual(self.stop(), {
            "systemMessage": "Surviving mutants:\ndecision.py:1 (invert_boolean)",
        })
        records = journal_path(self.repo.root).read_text(encoding="utf-8").splitlines()
        record, = map(json.loads, records)
        self.assertEqual(record["kind"], "survived_mutant")
        self.assertEqual(record["detail"], ["decision.py:1 (invert_boolean)"])

    def test_max_gate_compares_committed_changes_to_last_green_head(self):
        self.configure("max")
        self.assertIsNone(self.stop())
        self.change_code()
        self.repo.commit()

        self.assertIn("decision.py:1 (invert_boolean)", self.stop()["systemMessage"])

    def test_max_gate_skips_mutation_with_less_than_thirty_seconds(self):
        self.configure("max", timeout_s=29)
        self.change_code()
        with patch.object(stop_gate.mutate, "analyze") as analyze:
            self.assertIsNone(stop_gate.handle({"cwd": str(self.repo.root)}))
        analyze.assert_not_called()
        self.assertFalse(journal_path(self.repo.root).exists())

    def test_lean_verify_skips_mutation(self):
        self.configure("lean")
        self.change_code()
        result = self.verify()
        self.assertEqual(result.code, 0, result.output)
        report = json.loads(result.output)
        self.assertIsNone(report["mutation"])
        self.assertEqual(report["surviving_mutants"], [])

    def test_missing_test_command_points_to_init(self):
        for args in (("--text",), ()):
            with self.subTest(args=args):
                result = self.verify(*args)
                self.assertEqual(result.code, 0, result.output)
                message = result.output if args else json.loads(result.output)["message"]
                self.assertIn("/fablify:init", message)
