import json
import subprocess
import sys
import unittest

from scripts.fablify.config import load_config
from scripts.fablify.journal import journal_path
from scripts.fablify.scope import out_of_scope
from tests.helpers.hookrun import ROOT, run_launcher
from tests.helpers.toyrepo import ToyRepo


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.repo = ToyRepo(self)
        self.repo.write("README.md", "Before\n")
        self.repo.write("src/example.py", "before\n")
        base = self.repo.commit()
        template = (ROOT / "tests/fixtures/plans/valid.md").read_text(encoding="utf-8")
        self.repo.write(".fablify/plans/example.md", template.replace("example.py\ntests/**", "src/**"))
        self.marker = self.repo.write(".fablify/state/active-plan.json", json.dumps({
            "slug": "example",
            "base_head": base,
        }))
        self.repo.write("README.md", "After\n")
        self.repo.write("src/example.py", "after\n")

    def stop(self):
        result = run_launcher("stop_gate", {"cwd": str(self.repo.root)})
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout else {}

    def test_scope_check_from_plan_base(self):
        self.repo.commit()
        self.repo.write("docs/new.md", "New\n")
        config, _ = load_config(self.repo.root)
        self.assertEqual(out_of_scope(self.repo.root, config), ["README.md", "docs/new.md"])
        result = subprocess.run(
            [str(ROOT / "scripts/fablify-run"), "scope", "check"],
            cwd=self.repo.root, capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"out_of_scope": ["README.md", "docs/new.md"]})
        record = json.loads(journal_path(self.repo.root).read_text(encoding="utf-8"))
        self.assertEqual(record["kind"], "out_of_scope")
        self.assertEqual(record["detail"], ["README.md", "docs/new.md"])

    def test_warns_once_per_file_set_without_blocking(self):
        self.assertEqual(self.stop(), {"systemMessage": "Out of scope: README.md"})
        self.assertEqual(self.stop(), {})
        self.repo.write("README.md", "Another edit\n")
        self.assertEqual(self.stop(), {})
        new_file = self.repo.write("notes.md", "Notes\n")
        self.assertEqual(self.stop(), {"systemMessage": "Out of scope: README.md, notes.md"})
        new_file.unlink()
        self.assertEqual(self.stop(), {})
        records = [
            json.loads(line)
            for line in journal_path(self.repo.root).read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual([record["kind"] for record in records], ["out_of_scope"] * 2)
        self.assertEqual([record["detail"] for record in records], [
            ["README.md"], ["README.md", "notes.md"],
        ])

    def test_scope_exemptions(self):
        for settings in ({"extra_allow": ["README.md"]}, {"from_plan": False}):
            with self.subTest(settings=settings):
                self.repo.write(".fablify/config.json", json.dumps({"scope": settings}))
                self.assertEqual(self.stop(), {})
        self.marker.unlink()
        self.repo.configure()
        self.assertEqual(self.stop(), {})

    def test_warns_with_successful_tests_and_when_verification_is_disabled(self):
        self.repo.configure(f"{sys.executable} -c 'pass'")
        self.assertEqual(self.stop(), {"systemMessage": "Out of scope: README.md"})
        self.repo.write("notes.md", "Notes\n")
        self.repo.configure(enabled=False)
        self.assertEqual(self.stop(), {"systemMessage": "Out of scope: README.md, notes.md"})

    def test_blocking_turn_defers_warning_and_message_lists_at_most_ten_files(self):
        for index in range(11):
            self.repo.write(f"file-{index:02}.txt", "New\n")
        self.repo.configure(f"{sys.executable} -c 'raise SystemExit(1)'")
        blocked = self.stop()
        self.assertEqual(blocked.get("decision"), "block")
        self.assertNotIn("systemMessage", blocked)
        self.repo.configure(f"{sys.executable} -c 'pass'")
        shown = ", ".join(["README.md", *(f"file-{index:02}.txt" for index in range(9))])
        self.assertEqual(self.stop(), {"systemMessage": f"Out of scope: {shown} (+2 more)"})
