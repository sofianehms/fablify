import shlex
import unittest
from unittest.mock import patch

from tests.helpers.hookrun import hook_fixtures, registered_hooks, run_in_process
from tests.helpers.toyrepo import ToyRepo


class HookPerformanceTests(unittest.TestCase):
    @patch.dict("os.environ", {"CLAUDE_PLUGIN_OPTION_PROFILE": "max", "FABLIFY_DEBUG": "1"})
    def test_each_hook_runs_its_logic_in_under_one_second(self):
        for event, matcher, hook in registered_hooks():
            module = shlex.split(hook["command"])[1]
            repo = ToyRepo(self)
            repo.write("example.txt", "before\n")
            repo.commit()
            repo.configure('python -c "pass"')
            fixtures = list(hook_fixtures(event, matcher, repo.root))
            self.assertTrue(fixtures, f"No fixture for {event} {matcher}")
            for name, payload in fixtures:
                with self.subTest(module=module, fixture=name):
                    _, elapsed = run_in_process(module, payload)
                    self.assertLess(elapsed, 1, f"{module} took {elapsed:.3f} s")
