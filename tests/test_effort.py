import unittest

from scripts.fablify.frontmatter import parse_frontmatter
from tests.helpers.hookrun import ROOT


def metadata(path):
    return parse_frontmatter((ROOT / path).read_text(encoding="utf-8"))


class EffortTests(unittest.TestCase):
    def test_skill_effort(self):
        for skill, effort in (
            ("plan", "high"),
            ("debug", "high"),
            ("brainstorm", "medium"),
            ("execute", "medium"),
            ("tdd", "medium"),
            ("review", "medium"),
            ("verify", "medium"),
            ("lesson", "low"),
            ("init", "low"),
            ("status", "low"),
        ):
            with self.subTest(skill=skill):
                fields, _ = metadata(f"skills/{skill}/SKILL.md")
                self.assertEqual(fields.get("effort"), effort)

    def test_agent_effort_and_reviewer_default(self):
        arbiter, _ = metadata("agents/arbiter.md")
        implementer, _ = metadata("agents/implementer.md")
        reviewer, _ = metadata("agents/reviewer.md")
        self.assertEqual(arbiter.get("effort"), "high")
        self.assertEqual(implementer.get("effort"), "medium")
        self.assertNotIn("effort", reviewer)
        self.assertEqual(reviewer.get("model"), "sonnet")

    def test_review_passes_the_configured_model_to_the_reviewer(self):
        _, body = metadata("skills/review/SKILL.md")
        reviewer_step = body.split("- **review** or **rereview**.", 1)[1].split("- **fix**.", 1)[0]
        self.assertRegex(
            " ".join(reviewer_step.split()),
            r"Run `fablify-run config show` and read `config.review.model` "
            r".*?Launch the Agent tool with `subagent_type: fablify:reviewer`, "
            r"passing the configured value as its `model` argument\.",
        )

    def test_execute_invokes_review_before_finishing_when_configured(self):
        review, _ = metadata("skills/review/SKILL.md")
        _, body = metadata("skills/execute/SKILL.md")
        self.assertFalse(review.get("disable-model-invocation", False))
        self.assertRegex(" ".join(body.split()),
                         r"`fablify-run config show` and read `config.review.auto` .*?"
                         r"If its value is `before_plan_end`, invoke `/fablify:review` "
                         r".*?before declaring the plan finished\.")
