import re
import unittest
from urllib.parse import unquote, urlsplit

from scripts.fablify.frontmatter import parse_frontmatter
from tests.helpers.hookrun import ROOT


REQUIRED_SECTIONS = (
    "✨ Features",
    "🛠️ Install",
    "🚀 Run",
    "🧪 Develop",
    "🤝 Contribute",
    "🔒 Security",
    "🙏 Credits",
    "📄 License",
)
HEADING = re.compile(r"^(#{1,6}) (.+)$", re.MULTILINE)
LINK = re.compile(r"\[[^\]\n]+\]\(([^\s)]+)\)")


def heading_anchor(title):
    return re.sub(r"[^\w\-\s\ufe0f]", "", title.lower()).replace(" ", "-")


class ReadmeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = (ROOT / "README.md").read_text(encoding="utf-8")
        cls.headings = HEADING.findall(cls.readme)

    def test_required_sections(self):
        sections = {title for level, title in self.headings if level == "##"}
        self.assertFalse(set(REQUIRED_SECTIONS) - sections,
                         f"Missing sections: {set(REQUIRED_SECTIONS) - sections}")

    def test_summary_entries_link_to_headings(self):
        summary = re.search(
            r"^## 📋 Summary\n(.*?)(?=^#{1,2} |\Z)", self.readme, re.MULTILINE | re.DOTALL
        )
        self.assertIsNotNone(summary, "Missing summary")
        anchors = {heading_anchor(title) for _, title in self.headings}
        entries = [line for line in summary[1].splitlines() if line.startswith(("* ", "- "))]
        self.assertTrue(entries, "Summary has no entries")
        for entry in entries:
            with self.subTest(entry=entry):
                links = LINK.findall(entry)
                self.assertEqual(len(links), 1)
                self.assertTrue(links[0].startswith("#"))
                self.assertIn(unquote(links[0][1:]), anchors)

    def test_skill_commands(self):
        skills = {}
        for path in (ROOT / "skills").glob("*/SKILL.md"):
            fields, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
            skills[path.parent.name] = fields
        cited = set(re.findall(r"/fablify:([\w-]+)", self.readme))
        invocable = {name for name, fields in skills.items()
                     if fields.get("user-invocable") is not False}
        self.assertEqual(cited - skills.keys(), set(), "Unknown skill commands")
        self.assertEqual(invocable - cited, set(), "Undocumented user-invocable skills")

    def test_relative_links_point_to_files(self):
        for target in LINK.findall(self.readme):
            url = urlsplit(target)
            if url.scheme or url.netloc or not url.path or url.path.startswith("/"):
                continue
            with self.subTest(target=target):
                self.assertTrue((ROOT / unquote(url.path)).is_file())
