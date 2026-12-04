import json
import subprocess
import unittest

from scripts.fablify.frontmatter import parse_frontmatter
from scripts.fablify.review_state import validate
from tests.helpers.hookrun import ROOT
from tests.helpers.toyrepo import ToyRepo


FIXTURES = ROOT / "tests/fixtures/reviews"


def fixture(name):
    return (FIXTURES / f"{name}.txt").read_text(encoding="utf-8")


class ReviewStateTests(unittest.TestCase):
    def assert_finding(self, result, verdict, severity):
        self.assertEqual(result["verdict"], verdict)
        self.assertEqual([finding["severity"] for finding in result["findings"]], [severity])

    def test_valid_review(self):
        output = json.loads(fixture("valid"))
        output["verdict"] = "approve"
        result, warnings = validate(json.dumps(output), [])
        self.assert_finding(result, "changes_requested", "blocking")
        self.assertEqual(warnings, [])

    def test_blocking_without_evidence(self):
        result, warnings = validate(fixture("without-evidence"), [])
        self.assert_finding(result, "approve", "non_blocking")
        self.assertEqual(len(warnings), 1)

    def test_blocking_without_criterion(self):
        for category in ("untested", "security", "data_loss", "behavior", "other", "criterion"):
            with self.subTest(category=category):
                output = json.loads(fixture("valid"))
                output["findings"][0].update(category=category, criterion=None)
                result, warnings = validate(json.dumps(output), [])
                if category in ("other", "criterion"):
                    self.assert_finding(result, "approve", "non_blocking")
                    self.assertEqual(len(warnings), 1)
                else:
                    self.assert_finding(result, "changes_requested", "blocking")
                    self.assertEqual(warnings, [])

    def test_out_of_scope_finding(self):
        for severity in ("blocking", "non_blocking", "followup"):
            with self.subTest(severity=severity):
                output = json.loads(fixture("out-of-scope"))
                output["findings"][0]["severity"] = severity
                result, warnings = validate(json.dumps(output), ["README.md"])
                self.assert_finding(result, "approve", "followup")
                self.assertEqual(len(warnings), int(severity != "followup"))

    def test_extracts_first_object_from_surrounding_text(self):
        result, warnings = validate(fixture("surrounded") + "{}", [])
        self.assert_finding(result, "changes_requested", "blocking")
        self.assertEqual(result["findings"][0]["id"], "missing-check")
        self.assertEqual(warnings, [])

    def test_extracts_object_after_bracketed_prose(self):
        for heading in ("[Review summary]", "[x] checked\n[ ] pending", "See [1] and [note].",
                        "[2 issues found", "[12 findings reported]"):
            with self.subTest(heading=heading):
                result, _ = validate(f"{heading}\n{fixture('surrounded')}", [])
                self.assert_finding(result, "changes_requested", "blocking")
                self.assertEqual(result["findings"][0]["id"], "missing-check")

    def test_unreadable_output(self):
        with self.assertRaisesRegex(ValueError, "no readable JSON object"):
            validate(fixture("unreadable"), [])

    def test_rejects_reviews_nested_in_containers(self):
        review = '{"verdict":"changes_requested","findings":[]}'
        for prefix, suffix in (
            ('{"review": ', ""),
            ('{review: ', "}"),
            ('{"review": ', "}"),
            ('[null, ', ""),
            ('[2, ', ""),
            ("[", "]"),
        ):
            with self.subTest(prefix=prefix, suffix=suffix):
                with self.assertRaises(ValueError):
                    validate(f"Review follows.\n{prefix}{review}{suffix}", [])

    def test_rejects_invalid_fields(self):
        for field, value in (("severity", "minor"), ("category", "typo"), ("line", True),
                             ("criterion", 1), ("evidence", None)):
            with self.subTest(field=field):
                output = json.loads(fixture("valid"))
                output["findings"][0][field] = value
                with self.assertRaisesRegex(ValueError, field):
                    validate(json.dumps(output), [])
        with self.assertRaisesRegex(ValueError, "verdict"):
            validate('{}' + fixture("valid"), [])

    def test_reviewer_disallows_edits(self):
        fields, _ = parse_frontmatter((ROOT / "agents/reviewer.md").read_text(encoding="utf-8"))
        self.assertTrue({"Write", "Edit", "MultiEdit", "NotebookEdit"} <= set(fields["disallowedTools"]))

    def run_validator(self, name, *args, cwd=ROOT):
        return subprocess.run(
            [str(ROOT / "scripts/fablify-run"), "review_state", "validate",
             str(FIXTURES / f"{name}.txt"), *args],
            cwd=cwd, capture_output=True, text=True, timeout=5,
        )

    def test_cli_explicit_scope(self):
        result = self.run_validator("out-of-scope", "--out-of-scope", '["README.md"]')
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assert_finding(output, "approve", "followup")
        self.assertEqual(len(output["warnings"]), 1)

    def test_cli_unreadable_output_and_invalid_scope(self):
        for result in (
            self.run_validator("unreadable", "--out-of-scope", "[]"),
            self.run_validator("truncated-wrapper", "--out-of-scope", "[]"),
            self.run_validator("valid", "--out-of-scope", "{}"),
        ):
            self.assertEqual(result.returncode, 1)
            output = json.loads(result.stdout)
            self.assertEqual(output["status"], "error")
            self.assertNotIn("verdict", output)

    def test_cli_uses_active_plan_scope_by_default(self):
        repo = ToyRepo(self)
        repo.write("README.md", "Before\n")
        base = repo.commit()
        template = (ROOT / "tests/fixtures/plans/valid.md").read_text(encoding="utf-8")
        repo.write(".fablify/plans/example.md", template)
        repo.write(".fablify/state/active-plan.json", json.dumps({
            "slug": "example",
            "base_head": base,
        }))
        repo.write("README.md", "After\n")
        result = self.run_validator("out-of-scope", cwd=repo.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_finding(json.loads(result.stdout), "approve", "followup")

        result = self.run_validator("out-of-scope", "--out-of-scope", "[]", cwd=repo.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_finding(json.loads(result.stdout), "changes_requested", "blocking")
