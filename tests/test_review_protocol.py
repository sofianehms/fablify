import json
import subprocess
import unittest

from tests.helpers.hookrun import ROOT
from tests.helpers.toyrepo import ToyRepo


class ReviewProtocolTests(unittest.TestCase):
    slug = "adhoc-2026-12-02"

    def setUp(self):
        self.repo = ToyRepo(self)
        self.repo.write("example.py", "value = 1\n")
        self.base = self.repo.commit()
        self.path = self.repo.root / ".fablify/review" / f"{self.slug}.json"
        self.finding = {
            "id": "missing-check", "severity": "blocking", "category": "behavior",
            "criterion": None, "file": "example.py", "line": 1,
            "evidence": "The input is used without a check",
            "summary": "Check the input before using it", "regression_of": None,
        }

    def run_command(self, command, *args, succeeds=True):
        result = subprocess.run(
            [str(ROOT / "scripts/fablify-run"), "review_state", command, *args],
            cwd=self.repo.root, capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0 if succeeds else 1, result.stdout + result.stderr)
        return result.stdout.strip()

    def protocol(self, command, *args, **kwargs):
        return self.run_command(command, self.slug, *args, **kwargs)

    def record(self, *findings, validate=True):
        output = json.dumps({
            "verdict": "changes_requested" if findings else "approve", "findings": findings,
        })
        if validate:
            raw = self.repo.write(".fablify/raw-review.json", output)
            output = self.run_command("validate", str(raw))
        self.protocol("record", output)

    def snapshot(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def fix_first_round(self):
        self.record(self.finding)
        self.assertEqual(self.protocol("next"), "fix")
        self.assertEqual(self.snapshot()["phase"], "fixing")
        self.assertEqual(self.protocol("next"), "fix")
        self.protocol("fixed")
        self.assertEqual(self.snapshot()["phase"], "fixed")
        self.assertEqual(self.protocol("next"), "rereview")

    def test_approve_first_round(self):
        self.assertEqual(self.protocol("next"), "review")
        self.assertFalse(self.path.exists())
        self.assertEqual(json.loads(self.protocol("history")), [])
        self.record()
        self.assertEqual(self.protocol("next"), "done")
        self.assertEqual(self.snapshot(), {
            "slug": self.slug, "base": self.base, "phase": "review", "status": "approved",
            "rounds": [{"n": 1, "verdict": "approve", "findings": []}],
        })

    def test_fix_then_approve_second_round(self):
        self.assertEqual(self.protocol("next"), "review")
        self.fix_first_round()
        self.repo.commit()
        self.record()
        self.assertEqual(self.protocol("next"), "done")
        state = self.snapshot()
        self.assertEqual(state["base"], self.base)
        self.assertEqual(state["phase"], "review")
        self.assertEqual(state["status"], "approved")
        history = json.loads(self.protocol("history"))
        self.assertEqual(history, [
            {"n": 1, "verdict": "changes_requested", "findings": [self.finding]},
            {"n": 2, "verdict": "approve", "findings": []},
        ])

    def test_new_hunt_downgraded_in_second_round(self):
        self.fix_first_round()
        other = dict(self.finding, id="new-other", category="other")
        behavior = dict(self.finding, id="new-behavior")
        self.record(other, behavior, validate=False)
        last = self.snapshot()["rounds"][-1]
        self.assertEqual(last["verdict"], "approve")
        self.assertEqual([finding["severity"] for finding in last["findings"]],
                         ["non_blocking", "non_blocking"])
        self.assertEqual(self.protocol("next"), "done")

    def test_regression_and_other_exceptions_stay_blocking_in_second_round(self):
        self.fix_first_round()
        self.record(
            dict(self.finding, id="regression", category="other", regression_of=self.finding["id"]),
            dict(self.finding, id="criterion", category="criterion", criterion="C1"),
            dict(self.finding, id="security", category="security"),
            dict(self.finding, id="data-loss", category="data_loss"),
        )
        last = self.snapshot()["rounds"][-1]
        self.assertEqual(last["verdict"], "changes_requested")
        self.assertEqual([finding["severity"] for finding in last["findings"]], ["blocking"] * 4)
        self.assertEqual(self.protocol("next"), "arbitrate")

    def test_fixed_requires_a_round_awaiting_a_fix(self):
        error = json.loads(self.protocol("fixed", succeeds=False))
        self.assertIn("No review round is awaiting a fix", error["error"])
        self.assertFalse(self.path.exists())
        self.record(self.finding)
        original = self.path.read_bytes()
        self.protocol("fixed", succeeds=False)
        self.assertEqual(self.path.read_bytes(), original)

    def test_arbitrate_then_finish_and_append_followups(self):
        self.fix_first_round()
        self.record(dict(self.finding, id="regression", regression_of=self.finding["id"]))
        self.assertEqual(self.protocol("next"), "arbitrate")
        path = self.repo.write(".fablify/followups.md", "# Existing follow-ups\r\nPrevious entry")
        original = path.read_bytes()
        self.protocol("followups", json.dumps([
            {"summary": "Revisit the input check", "file": "example.py"},
            {"summary": "Cover the related path", "file": "other.py"},
        ]))
        self.protocol("arbitrated")
        self.assertEqual(self.protocol("next"), "done")
        self.assertEqual(self.snapshot()["status"], "arbitrated")
        contents = path.read_bytes()
        self.assertTrue(contents.startswith(original + b"\n"))
        lines = contents[len(original) + 1:].decode().splitlines()
        for line, entry in zip(lines, ("Revisit the input check (example.py)",
                                       "Cover the related path (other.py)")):
            self.assertRegex(line, rf"^- \d{{4}}-\d{{2}}-\d{{2}} \[{self.slug}\] ")
            self.assertTrue(line.endswith(entry))
        self.assertEqual(len(lines), 2)

    def test_configured_round_limit(self):
        self.repo.write(".fablify/config.json", '{"review": {"max_rounds": 1}}')
        self.record(self.finding)
        self.assertEqual(self.protocol("next"), "arbitrate")

    def test_active_plan_uses_its_base_and_validated_file(self):
        plan = (ROOT / "tests/fixtures/plans/valid.md").read_text(encoding="utf-8")
        self.repo.write(".fablify/plans/example.md", plan)
        self.repo.write(".fablify/state/active-plan.json", json.dumps({
            "slug": "example", "base_head": self.base,
        }))
        self.repo.write("example.py", "value = 2\n")
        self.assertNotEqual(self.repo.commit(), self.base)
        raw = self.repo.write(".fablify/raw-review.json", '{"verdict":"approve","findings":[]}')
        validated = self.repo.write(".fablify/validated.json", self.run_command("validate", str(raw)))
        self.run_command("record", "example", str(validated))
        snapshot = self.repo.root / ".fablify/review/example.json"
        self.assertEqual(json.loads(snapshot.read_text(encoding="utf-8"))["base"], self.base)

    def test_corrupted_state_is_reported_and_preserved(self):
        for contents in ("{", "null", '{"rounds":[]}'):
            with self.subTest(contents=contents):
                self.repo.write(f".fablify/review/{self.slug}.json", contents)
                for command, args in (
                    ("next", ()), ("history", ()), ("fixed", ()), ("arbitrated", ()),
                    ("record", ('{"verdict":"approve","findings":[]}',)),
                    ("followups", ('[]',)),
                ):
                    error = json.loads(self.protocol(command, *args, succeeds=False))
                    self.assertIn("Corrupted review state", error["error"])
                    self.assertEqual(self.path.read_text(encoding="utf-8"), contents)
