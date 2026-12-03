import json
import shlex
import sys
import unittest

from tests.helpers.hookrun import ROOT, run_launcher
from tests.helpers.toyrepo import ToyRepo


PROFILES = ("lean", "balanced", "max")


class ProfileTests(unittest.TestCase):
    def project(self, profile):
        repo = ToyRepo(self)
        repo.write(".gitignore", ".fablify/\n")
        repo.write("pkg/feature.py", "enabled = False\n")
        repo.commit()
        repo.write(".fablify/config.json", json.dumps({
            "profile": profile,
            "test_cmd": shlex.join([sys.executable, "-m", "unittest"]),
        }))
        return repo

    def hook(self, repo, module, **event):
        result = run_launcher(
            module, {**event, "cwd": str(repo.root)},
            env={"TMPDIR": str(repo.root / ".fablify"), "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        return json.loads(result.stdout) if result.stdout else None

    def test_replay_blocks_or_warns_and_only_max_runs_mutation(self):
        for profile in PROFILES:
            with self.subTest(profile=profile):
                repo = self.project(profile)
                repo.write("pkg/feature.py", "enabled = True\n")
                repo.write("test_feature.py", """\
import unittest

from pkg.feature import enabled


class FeatureTests(unittest.TestCase):
    def test_enabled_is_a_boolean(self):
        self.assertIsInstance(enabled, bool)
""")
                response = self.hook(repo, "stop_gate")
                replay_warning = "test_feature.py passes on the previous code"
                if profile == "lean":
                    self.assertNotIn("decision", response)
                    self.assertIn(replay_warning, response["systemMessage"])
                else:
                    self.assertEqual(response["decision"], "block")
                    self.assertIn(replay_warning, response["reason"])
                mutation_warning = "Surviving mutants:\npkg/feature.py:1 (invert_boolean)"
                if profile == "max":
                    self.assertIn(mutation_warning, response["systemMessage"])
                else:
                    self.assertNotIn("Surviving mutants", response.get("systemMessage", ""))

    def test_read_before_guard_warns_or_asks(self):
        for profile in PROFILES:
            with self.subTest(profile=profile):
                repo = self.project(profile)
                events = {}
                for module in ("pre_edit", "post_edit"):
                    fixture = ROOT / f"tests/fixtures/hooks/{module}.json"
                    event = json.loads(fixture.read_text(encoding="utf-8"))
                    event["tool_input"].update(
                        file_path=str(repo.root / "pkg/use.py"),
                        new_string="from .feature import enabled",
                    )
                    events[module] = self.hook(repo, module, **event)

                message = "pkg/feature.py: used but not read in this session"
                if profile == "max":
                    self.assertEqual(events["pre_edit"]["hookSpecificOutput"], {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "ask",
                        "permissionDecisionReason": message,
                    })
                    self.assertIsNone(events["post_edit"])
                else:
                    self.assertIsNone(events["pre_edit"])
                    warning = events["post_edit"]["hookSpecificOutput"]
                    self.assertEqual(warning["additionalContext"], message)

    def test_only_balanced_suggests_review_on_the_second_red_block(self):
        for profile in PROFILES:
            with self.subTest(profile=profile):
                repo = self.project(profile)
                repo.write("test_feature.py", """\
import unittest


class FeatureTests(unittest.TestCase):
    def test_feature(self):
        self.fail("still red")
""")
                for attempt in (1, 2, 3):
                    repo.write("attempt.txt", str(attempt))
                    response = self.hook(repo, "stop_gate", stop_hook_active=attempt > 1)
                    self.assertEqual(response["decision"], "block")
                    self.assertIn("still red", response["reason"])
                    self.assertEqual("/fablify:review" in response["reason"],
                                     profile == "balanced" and attempt == 2)
