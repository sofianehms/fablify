from tests.test_plan import PlanRepoTestCase


class ExecuteFlowTests(PlanRepoTestCase):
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
