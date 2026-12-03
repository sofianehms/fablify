from collections import Counter
import re
import shlex
import unittest

from tests.helpers.hookrun import ROOT, registered_hooks


class WhatItRunsTests(unittest.TestCase):
    def test_document_has_required_sections(self):
        document = (ROOT / "docs/WHAT-IT-RUNS.md").read_text(encoding="utf-8")
        headings = document.splitlines()
        for section in ("Profiles", "Data written", "Uninstall"):
            with self.subTest(section=section):
                self.assertIn(f"## {section}", headings, f"Missing section: {section}")

    def test_document_matches_hook_manifest(self):
        document = (ROOT / "docs/WHAT-IT-RUNS.md").read_text(encoding="utf-8")
        documented = Counter()
        for line in document.splitlines():
            if not line.startswith("|") or line.startswith(("| Event |", "| --- |")):
                continue
            cells = re.split(r"(?<!\\)\|", line)[1:-1]
            self.assertEqual(len(cells), 8, line)
            event, matcher, command, timeout = (cell.strip().strip("`") for cell in cells[:4])
            launcher, module = shlex.split(command)
            self.assertEqual(launcher, "${CLAUDE_PLUGIN_ROOT}/scripts/fablify-run")
            documented[event, matcher.replace(r"\|", "|"), module, int(timeout)] += 1

        expected = Counter(
            (event, matcher or "—", shlex.split(hook["command"])[1], hook["timeout"])
            for event, matcher, hook in registered_hooks()
        )
        self.assertTrue(expected)
        self.assertTrue(all(count == 1 for count in expected.values()))
        self.assertEqual(documented, expected)
