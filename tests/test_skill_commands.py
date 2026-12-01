import os
import re
import subprocess
import unittest

from scripts.fablify.frontmatter import parse_frontmatter
from tests.helpers.hookrun import ROOT
from tests.test_frontmatter import metadata_paths


COMMAND = re.compile(r"\bfablify-run[ \t]+([\w-]+)[ \t]+([\w-]+)", re.ASCII)


class SkillCommandsTests(unittest.TestCase):
    def test_referenced_subcommands_exist(self):
        skills, agents = metadata_paths()
        for path in skills + agents:
            for module, command in sorted(set(COMMAND.findall(path.read_text(encoding="utf-8")))):
                with self.subTest(path=path.relative_to(ROOT), module=module, command=command):
                    result = subprocess.run(
                        [str(ROOT / "scripts/fablify-run"), module, command, "--help"],
                        cwd=ROOT, text=True, capture_output=True, timeout=5,
                        stdin=subprocess.DEVNULL, env={**os.environ, "FABLIFY_DEBUG": "1"},
                    )
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn(f"usage: fablify-run {module} {command}", result.stdout)

    def test_brainstorm_tools_are_read_only(self):
        path = ROOT / "skills/brainstorm/SKILL.md"
        fields, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        self.assertEqual(fields["allowed-tools"], "Read, Grep, Glob")
