from tests.helpers.hookrun import ROOT
from tests.test_plan import PlanRepoTestCase


class ExecuteFlowTests(PlanRepoTestCase):
    def test_main_context_verifies_delegated_step_before_checking_it(self):
        skill = (ROOT / "skills/execute/SKILL.md").read_text(encoding="utf-8")
        self.assertRegex(
            " ".join(skill.split()),
            r"`subagent_type: fablify:implementer`.*?"
            r"Run the resolved verification command in the main context, even when "
            r"the implementer reports success\..*?"
            r"Only after verification succeeds, run `fablify-run plan check <Sn>`",
        )

    def test_runner_checks_three_steps_in_order(self):
        self.plan("activate", "example")
        for step in ("S1", "S2", "S3"):
            with self.subTest(step=step):
                current = self.plan("current")
                self.assertEqual(current["status"], "active")
                self.assertEqual(current["step"]["id"], step)
                self.assertTrue(current["step"]["verify"])
                self.assertEqual(self.plan("check", step), {"status": "checked", "id": step})

        self.assertEqual(self.plan("current"), {"status": "done"})
        self.assertEqual(self.path.read_text(), self.valid.replace("[ ] S", "[x] S"))
