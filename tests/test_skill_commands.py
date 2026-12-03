import os
import re
import subprocess
import unittest

from scripts.fablify.frontmatter import parse_frontmatter
from tests.helpers.hookrun import ROOT
from tests.test_frontmatter import metadata_paths


COMMAND = re.compile(r"\bfablify-run[ \t]+([\w-]+)[ \t]+(\w[\w-]*)", re.ASCII)


def referenced_commands(text):
    return set(COMMAND.findall(re.sub(r"\\\r?\n", "", text)))


class SkillCommandsTests(unittest.TestCase):
    def test_referenced_subcommands_exist(self):
        skills, agents = metadata_paths()
        for path in skills + agents:
            for module, command in sorted(referenced_commands(path.read_text(encoding="utf-8"))):
                with self.subTest(path=path.relative_to(ROOT), module=module, command=command):
                    result = subprocess.run(
                        [str(ROOT / "scripts/fablify-run"), module, command, "--help"],
                        cwd=ROOT, text=True, capture_output=True, timeout=5,
                        stdin=subprocess.DEVNULL, env={**os.environ, "FABLIFY_DEBUG": "1"},
                    )
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn(f"usage: fablify-run {module} {command}", result.stdout)

    def test_extracts_commands_across_shell_continuations(self):
        for newline in ("\n", "\r\n"):
            with self.subTest(newline=newline):
                continuation = chr(92) + newline
                text = (
                    "fablify-run " + continuation + "  plan " + continuation
                    + "  cur" + continuation + "rent\n"
                    + "fablify-run plan check <Sn>\n"
                    + "fablify-run verify --text\n"
                    + "fablify-run plan\nsummary"
                )
                self.assertEqual(referenced_commands(text), {("plan", "current"), ("plan", "check")})

    def test_brainstorm_tools_are_read_only(self):
        path = ROOT / "skills/brainstorm/SKILL.md"
        fields, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        self.assertEqual(fields["allowed-tools"], "Read, Grep, Glob")
