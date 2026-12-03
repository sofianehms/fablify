from datetime import datetime
import json
from stat import S_IMODE
import subprocess
import unittest

from scripts.fablify.plan import Step, parse
from tests.helpers.hookrun import ROOT
from tests.helpers.toyrepo import ToyRepo


FIXTURES = ROOT / "tests/fixtures/plans"
PLAN_PATH = ".fablify/plans/example.md"
ACTIVE_PATH = ".fablify/state/active-plan.json"


def run_plan(cwd, *args):
    return subprocess.run(
        [str(ROOT / "scripts/fablify-run"), "plan", *args],
        cwd=cwd, text=True, capture_output=True, timeout=5,
    )


class PlanRepoTestCase(unittest.TestCase):
    def setUp(self):
        self.repo = ToyRepo(self)
        self.repo.commit()
        self.valid = (FIXTURES / "valid.md").read_text(encoding="utf-8")
        self.path = self.repo.write(PLAN_PATH, self.valid)

    def plan(self, *args, code=0):
        result = run_plan(self.repo.root, *args)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)


class PlanValidationTests(unittest.TestCase):
    def test_parse_valid_plan(self):
        plan = parse((FIXTURES / "valid.md").read_text(encoding="utf-8"))
        self.assertEqual(plan.goal, "Make the example predictable.")
        self.assertEqual(plan.allowed_files, ("example.py", "tests/**"))
        self.assertEqual([entry.id for entry in plan.criteria], ["AC1", "AC2"])
        self.assertEqual(plan.steps[2], Step(
            line=24,
            id="S3",
            description="Verify the output.",
            checked=False,
            verify='test "$(python3 example.py)" = expected',
        ))

    def test_validate_fixtures(self):
        for name, message in (
            ("valid.md", None),
            ("no-criteria.md", "Missing section ## Acceptance criteria"),
            ("duplicate-steps.md", "Duplicate identifier S2"),
        ):
            with self.subTest(name=name):
                result = run_plan(ROOT, "validate", str(FIXTURES / name))
                self.assertEqual(result.stderr, "")
                self.assertEqual(result.returncode, int(message is not None), result.stdout)
                payload = json.loads(result.stdout)
                if message is None:
                    self.assertEqual(payload, {"status": "valid"})
                else:
                    self.assertEqual(payload["status"], "error")
                    self.assertIn(message, payload["error"])

    def test_empty_criteria_duplicate_criteria_and_missing_verification(self):
        text = (FIXTURES / "valid.md").read_text(encoding="utf-8")
        variants = (
            (text.replace("AC2:", "AC1:"), "Duplicate identifier AC1"),
            ("\n".join(line for line in text.splitlines() if not line.startswith("- [ ] AC")),
             "## Acceptance criteria must contain at least one entry"),
            (text.replace(" (verify: python3 example.py)", ""), "Invalid entry in ## Steps"),
        )
        for invalid, message in variants:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                parse(invalid)


class PlanTests(PlanRepoTestCase):
    def test_activate_records_git_head_and_deactivate_removes_state(self):
        active = self.plan("activate", "example")
        self.assertEqual(active["slug"], "example")
        self.assertEqual(active["base_head"], self.repo.git("rev-parse", "HEAD"))
        self.assertIsNotNone(datetime.fromisoformat(active["date"]).utcoffset())
        path = self.repo.root / ACTIVE_PATH
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), active)
        self.assertEqual(self.plan("deactivate"), {"status": "inactive"})
        self.assertFalse(path.exists())
        self.assertEqual(self.plan("deactivate"), {"status": "inactive"})
        self.assertEqual(self.plan("current", code=1)["error"], "No active plan")

    def test_invalid_activation_preserves_active_plan(self):
        active = self.plan("activate", "example")
        self.repo.write(".fablify/plans/invalid.md", "# Plan: Incomplete\n")
        for slug in ("../example", "invalid"):
            with self.subTest(slug=slug):
                self.assertEqual(self.plan("activate", slug, code=1)["status"], "error")
                self.assertEqual(json.loads((self.repo.root / ACTIVE_PATH).read_text()), active)

    def test_check_changes_only_s2_and_current_advances_to_s3(self):
        before = self.valid.replace("[ ] S1:", "[X] S1:").replace("\n", "\r\n")
        self.path.write_bytes(before.encode("utf-8"))
        self.plan("activate", "example")
        self.assertEqual(self.plan("current")["step"]["id"], "S2")
        self.plan("check", "S2")
        self.plan("check", "S2")
        self.assertEqual(self.plan("check", "S9", code=1)["error"], "Unknown step S9")
        self.assertEqual(self.path.read_bytes(), before.replace("[ ] S2:", "[x] S2:").encode())
        self.assertEqual(self.plan("current")["step"]["id"], "S3")

    def test_summary_retains_goal_and_current_step_when_truncated(self):
        self.path.write_text(self.valid.replace("expected result.", "expected " + "result " * 250 + "end."))
        self.plan("activate", "example")
        summary = self.plan("summary", "--max-chars", "1200")["summary"]
        self.assertLessEqual(len(summary), 1200)
        self.assertIn("Goal: Make the example predictable.", summary)
        self.assertIn("Current step: S1: Create the example.", summary)
        self.assertIn("Acceptance criteria:\n- AC1:", summary)
        self.assertTrue(summary.endswith("result…"))
        for limit in (0, 1, 25):
            with self.subTest(limit=limit):
                self.assertLessEqual(len(self.plan("summary", "--max-chars", str(limit))["summary"]), limit)

    def test_summary_retains_current_step_with_a_long_goal(self):
        self.path.write_text(self.valid.replace("predictable.", "predictable " * 250 + "end."))
        self.plan("activate", "example")
        summary = self.plan("summary", "--max-chars", "1200")["summary"]
        self.assertLessEqual(len(summary), 1200)
        self.assertTrue(summary.startswith("Goal: Make the example predictable"))
        self.assertIn("Current step: S1: Create the example.", summary)

    def test_check_preserves_existing_plan_modes(self):
        for mode in (0o644, 0o640):
            with self.subTest(mode=oct(mode)):
                self.path.write_text(self.valid, encoding="utf-8")
                self.path.chmod(mode)
                self.plan("activate", "example")
                self.plan("check", "S1")
                self.assertEqual(S_IMODE(self.path.stat().st_mode), mode)

    def test_summary_preserves_complete_goal_and_step_before_long_criteria(self):
        goal = "https://example.invalid/" + "a" * 850
        step = "https://example.invalid/" + "b" * 250
        text = self.valid.replace("Make the example predictable.", goal)
        text = text.replace("Create the example.", step)
        text = text.replace("expected result.", "expected " + "result " * 250 + "end.")
        self.path.write_text(text, encoding="utf-8")
        self.plan("activate", "example")
        for limit in (1200, len(f"Goal: {goal}\nCurrent step: S1: {step}")):
            with self.subTest(limit=limit):
                summary = self.plan("summary", "--max-chars", str(limit))["summary"]
                self.assertLessEqual(len(summary), limit)
                self.assertEqual(summary.splitlines()[:2], [f"Goal: {goal}", f"Current step: S1: {step}"])

    def test_summary_keeps_prefixes_of_unbroken_goal_and_step(self):
        goal = "https://example.invalid/" + "a" * 1200
        step = "https://example.invalid/" + "b" * 1200
        text = self.valid.replace("Make the example predictable.", goal)
        self.path.write_text(text.replace("Create the example.", step), encoding="utf-8")
        self.plan("activate", "example")
        summary = self.plan("summary", "--max-chars", "1200")["summary"]
        self.assertEqual(len(summary), 1200)
        self.assertIn(f"Goal: {goal[:100]}", summary)
        self.assertIn(f"Current step: S1: {step[:100]}", summary)
        self.assertEqual(summary.count("…"), 2)
