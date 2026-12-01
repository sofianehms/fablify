import shlex
import unittest

from tests.helpers.hookrun import ROOT, registered_hooks


class HooksJsonTests(unittest.TestCase):
    def test_registered_commands_have_a_timeout_and_module(self):
        hooks = list(registered_hooks())
        self.assertTrue(hooks)
        for event, matcher, hook in hooks:
            with self.subTest(event=event, matcher=matcher, command=hook.get("command")):
                self.assertEqual(hook["type"], "command")
                timeout = hook.get("timeout")
                self.assertIs(type(timeout), int)
                self.assertGreater(timeout, 0)
                command = hook["command"]
                self.assertTrue(command.startswith('"${CLAUDE_PLUGIN_ROOT}/scripts/fablify-run" '))
                _, module = shlex.split(command)
                self.assertRegex(module, r"^[a-z_]+$")
                self.assertTrue((ROOT / "scripts/fablify" / f"{module}.py").is_file())
