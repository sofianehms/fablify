import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import time
import unittest

from scripts.fablify import gitutil, mutate, proc
from scripts.fablify.config import load_config
from tests.helpers.hookrun import ROOT
from tests.helpers.toyrepo import ToyRepo


FIXTURES = Path(__file__).parent / "fixtures" / "mutate"


class MutationTests(unittest.TestCase):
    def setUp(self):
        self.repo = ToyRepo(self)
        self.repo.write("decision.py", "def decide(left, right, events):\n    return None\n")
        self.base = self.repo.commit()
        self.command = [sys.executable, "-B", "-m", "unittest", "tests.test_decision"]
        self.settings = {"max_mutants": 20, "budget_s": 15}

    def fixture(self, name):
        return (FIXTURES / name).read_text(encoding="utf-8")

    def python_fixture(self, strength):
        self.repo.write("decision.py", self.fixture("decision.py"))
        self.repo.write("tests/__init__.py", "")
        self.repo.write("tests/test_decision.py", self.fixture(strength + ".py.txt"))

    def configure(self):
        self.repo.write(".fablify/config.json", json.dumps({
            "test_cmd": shlex.join(self.command), "mutation": self.settings,
        }))

    def analyze(self):
        self.configure()
        before = gitutil.fingerprint(self.repo.root)
        cfg, _ = load_config(self.repo.root)
        result = mutate.analyze(self.repo.root, self.base, cfg)
        self.assertEqual(gitutil.fingerprint(self.repo.root), before)
        worktrees = self.repo.git("worktree", "list", "--porcelain").splitlines()
        self.assertEqual([line for line in worktrees if line.startswith("worktree ")],
                         [f"worktree {self.repo.root}"])
        return result

    def test_weak_suite_leaves_survivors(self):
        self.python_fixture("weak")
        result = self.analyze()
        survivors = [row for row in result["mutants"] if row["status"] == "survived"]
        self.assertIn({"file": "decision.py", "line": 6, "operator": "call_to_pass",
                       "status": "survived"}, survivors)

    def test_strong_suite_kills_every_mutant(self):
        self.python_fixture("strong")
        result = self.analyze()
        self.assertEqual(len(result["mutants"]), 9)
        self.assertEqual({row["status"] for row in result["mutants"]}, {"killed"})
        self.assertEqual(result["score"], "9/9")
        self.assertFalse(result["budget_exhausted"])

    def test_only_the_modified_line_is_mutated(self):
        source = "def decide(left, right, events):\n    return left == right and False\n"
        self.repo.write("decision.py", source)
        self.base = self.repo.commit()
        source = source.replace("    return", "    enabled = True\n    return")
        self.repo.write("decision.py", source)
        self.command = [sys.executable, "-B", "-c",
                        "from pathlib import Path\n"
                        "assert Path('decision.py').read_text() == "
                        + repr(source.replace("enabled = True", "enabled = False"))]
        self.assertEqual(self.analyze()["mutants"], [
            {"file": "decision.py", "line": 2, "operator": "invert_boolean",
             "status": "survived"},
        ])

    def test_two_second_budget_and_timeout_cleanup(self):
        self.python_fixture("strong")
        self.settings["budget_s"] = 2
        self.command = [sys.executable, "-B", "-c", "import time; time.sleep(10)"]
        start = time.monotonic()
        result = self.analyze()
        self.assertLess(time.monotonic() - start, 5)
        self.assertTrue(result["budget_exhausted"])
        self.assertEqual([row["status"] for row in result["mutants"]], ["timeout"])
        self.assertEqual(result["score"], "0/1")

    def test_selection_is_repeatable_and_spread_across_files(self):
        self.python_fixture("weak")
        self.repo.write("other.py", "value = False\n")
        self.base = self.repo.commit()
        self.repo.write("other.py", "value = True\n")
        self.repo.write("decision.py", self.fixture("decision.py").replace(" < ", " <= "))
        self.settings["max_mutants"] = 2
        first = self.analyze()
        self.assertEqual(first, self.analyze())
        self.assertEqual({row["file"] for row in first["mutants"]},
                         {"decision.py", "other.py"})

    def test_runs_from_head_with_current_test_changes_and_deletions(self):
        self.repo.write("decision.py", "value = True\n")
        self.repo.write("legacy.txt", "obsolete\n")
        self.repo.commit()
        (self.repo.root / "legacy.txt").unlink()
        self.repo.write("tests/__init__.py", "")
        self.repo.write("tests/test_decision.py",
                        "from pathlib import Path\n"
                        "import unittest\n"
                        "from decision import value\n"
                        "class Check(unittest.TestCase):\n"
                        "    def test_current_files(self):\n"
                        "        self.assertFalse(Path('legacy.txt').exists())\n"
                        "        self.assertIs(value, False)\n")
        self.assertEqual(self.analyze()["mutants"], [
            {"file": "decision.py", "line": 1, "operator": "invert_boolean",
             "status": "survived"},
        ])

    def test_node_fixture_through_launcher(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is unavailable")
        source = self.fixture("decision.cjs")
        self.repo.write("decision.cjs", source.replace("right < 3", "right <= 3"))
        self.base = self.repo.commit()
        self.repo.write("decision.cjs", source.replace("right", "value"))
        self.command = [node, "--test", "decision.cjs"]
        self.configure()
        before = gitutil.fingerprint(self.repo.root)
        result = proc.run(
            [ROOT / "scripts/fablify-run", "mutate", "--base", self.base],
            cwd=self.repo.root, timeout_s=15, env=os.environ,
        )
        self.assertEqual(result.code, 0, result.output)
        report = json.loads(result.output)
        self.assertEqual(report["score"], "5/5")
        self.assertEqual(gitutil.fingerprint(self.repo.root), before)


class OperatorTests(unittest.TestCase):
    def test_javascript_ignores_literals_comments_and_longer_operators(self):
        source = mutate._Source(
            'const first = "true === false"; // ==\n'
            "const regex = /true[<]|false/; /* !== */\n"
            'const template = `true ${`nested ${"false"}`}`;\n'
            "if (first) /true/.test(first);\n"
            "const value = x >>> 1; x ||= false;\n"
            "function f() { return(x !== 2); }\n"
        )
        edits = list(mutate._js_edits(source))
        self.assertEqual([(edit.line, edit.operator) for edit in edits], [
            (5, "false -> true"), (6, "return_undefined"), (6, "!== -> ==="),
        ])
        self.assertIn("return undefined;", edits[1].apply(source.text))

    def test_python_offsets_preserve_unicode_comments_and_other_lines(self):
        source = mutate._Source("def f(é):\n    return (é\n            >= 2)  # note\n")
        edit, = [edit for edit in mutate._python_edits(source) if edit.operator == ">= -> <"]
        self.assertEqual(edit.line, 3)
        self.assertEqual(edit.apply(source.text), source.text.replace(">=", "<"))
