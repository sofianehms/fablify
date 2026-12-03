import json
import re
import shlex
import unittest

from tests.helpers.hookrun import ROOT, registered_hooks


class VersionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        for section in re.split(r"^## ", changelog, flags=re.MULTILINE)[1:]:
            heading, _, body = section.partition("\n")
            if heading != "[Unreleased]":
                cls.release_heading = heading
                cls.release_body = body
                break
        else:
            raise AssertionError("Missing versioned changelog section")

    def test_release_versions_match(self):
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        version = plugin["version"]
        self.assertRegex(version, r"\A[0-9]+\.[0-9]+\.[0-9]+\Z")
        release_version = re.fullmatch(r"\[([^\]]+)\] - .*", self.release_heading)
        self.assertIsNotNone(release_version, self.release_heading)
        self.assertEqual(release_version[1], version, "Changelog version")

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(
            re.findall(r"^!\[Release\]\(https://img\.shields\.io/badge/Release-([^-\n]+)-[^)]+\)$",
                       readme, re.MULTILINE),
            [version], "README release badge",
        )

        marketplace = json.loads(
            (ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8")
        )
        entries = [entry for entry in marketplace["plugins"] if entry["name"] == plugin["name"]]
        self.assertEqual(len(entries), 1, "Expected a single marketplace entry for the plugin")
        for label, manifest in (("Marketplace", marketplace), ("Marketplace entry", entries[0])):
            if "version" in manifest:
                self.assertEqual(manifest["version"], version, label)

    def test_release_date_format(self):
        self.assertRegex(self.release_heading, r"\A\[[^\]]+\] - [0-9]{4}-[0-9]{2}-[0-9]{2}\Z")

    def test_release_lists_every_registered_hook(self):
        for event, matcher, hook in registered_hooks():
            _, module = shlex.split(hook["command"])
            matcher_cell = "`" + matcher.replace("|", r"\|") + "`" if matcher else "—"
            with self.subTest(event=event, matcher=matcher, module=module):
                row = f"| `{event}` | {matcher_cell} | `{module}` | "
                self.assertRegex(self.release_body, rf"(?m)^{re.escape(row)}\S.* \|$")
