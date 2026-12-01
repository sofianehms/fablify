import unittest

from scripts.fablify.frontmatter import parse_frontmatter
from tests.helpers.hookrun import ROOT


def metadata_paths():
    return sorted(ROOT.glob("skills/*/SKILL.md")), sorted(ROOT.glob("agents/*.md"))


class FrontmatterTests(unittest.TestCase):
    def test_supported_values_and_body(self):
        fields, body = parse_frontmatter(
            "---\nname: example\ndescription: 'Example: details'\n"
            "enabled: true\nvisible: false\ninline: [Read, Write]\nempty: []\n"
            "block:\n  - Read\n  - Write\n---\n\n# Body\n---\n"
        )
        self.assertEqual(fields, {
            "name": "example",
            "description": "Example: details",
            "enabled": True,
            "visible": False,
            "inline": ["Read", "Write"],
            "empty": [],
            "block": ["Read", "Write"],
        })
        self.assertEqual(body, "\n# Body\n---\n")

    def test_body_without_frontmatter(self):
        self.assertEqual(parse_frontmatter("# Body\n"), ({}, "# Body\n"))

    def test_unclosed_frontmatter(self):
        with self.assertRaises(ValueError):
            parse_frontmatter("---\nname: example\n")

    def test_skill_and_agent_metadata(self):
        skills, agents = metadata_paths()
        for path in skills + agents:
            with self.subTest(path=path.relative_to(ROOT)):
                fields, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
                self.assertEqual(fields.get("name"), path.parent.name if path in skills else path.stem)
                description = fields.get("description")
                self.assertIsInstance(description, str)
                self.assertTrue(description.strip())
                self.assertLessEqual(len(description), 160)
                if "effort" in fields:
                    self.assertIn(fields["effort"], ("low", "medium", "high", "xhigh", "max"))

    def test_discipline_is_hidden(self):
        path = ROOT / "skills/discipline/SKILL.md"
        fields, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        self.assertIs(fields.get("disable-model-invocation"), True)
        self.assertIs(fields.get("user-invocable"), False)
