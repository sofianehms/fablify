import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.fablify.journal import journal_path
from scripts.fablify.lessons import active
from tests.helpers.hookrun import ROOT


class LessonsTests(unittest.TestCase):
    def launch(self, directory, *args):
        result = subprocess.run(
            [str(ROOT / "scripts/fablify-run"), "lessons", *args],
            cwd=directory, capture_output=True, text=True, timeout=5,
            env={**os.environ, "GIT_CEILING_DIRECTORIES": str(ROOT), "FABLIFY_NO_NETWORK": "1"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_commands_refuse_cross_project_symlinks(self):
        cases = (
            (("list",), ".fablify/lessons.md", (".fablify", ".fablify/lessons.md")),
            (("failures", "--since", "2026-03-02"), ".fablify/state/failures.jsonl",
             (".fablify", ".fablify/state", ".fablify/state/failures.jsonl")),
        )
        for args, filename, links in cases:
            for link in links:
                with self.subTest(link=link, command=args[0]), tempfile.TemporaryDirectory(dir=ROOT) as directory:
                    project = Path(directory) / "project"
                    sibling = Path(directory) / "sibling"
                    external = sibling / filename
                    external.parent.mkdir(parents=True)
                    if args[0] == "list":
                        external.write_text(
                            "## L-001 Sibling rule\n- Trigger: A change\n- Origin: Verification\n"
                            "- Date: 2026-03-02\n- Status: active\n", encoding="utf-8",
                        )
                    else:
                        external.write_text(
                            '{"date":"2026-03-02","kind":"red_gate","detail":["private/path.py"]}\n',
                            encoding="utf-8",
                        )
                    self.assertNotIn("systemMessage", self.launch(sibling, *args))
                    local = project / link
                    local.parent.mkdir(parents=True)
                    local.symlink_to(sibling / link)
                    self.assertEqual(json.loads(self.launch(project, *args)), {
                        "systemMessage": "Fablify: hook failed.",
                    })

    def test_active_cap_keeps_a_newest_first_prefix(self):
        older = (
            "## L-001 Short rule\n- Trigger: A change\n- Origin: Verification\n"
            "- Date: 2026-03-01\n- Status: active"
        )
        newer = older.replace("L-001 Short rule", "L-002 " + "Long rule " * 20).replace(
            "2026-03-01", "2026-03-02",
        )
        cap = len("Project lessons\n\n" + older)
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = Path(directory) / ".fablify/lessons.md"
            path.parent.mkdir()
            path.write_text(older, encoding="utf-8")
            self.assertEqual(active(directory, cap), "Project lessons\n\n" + older)
            path.write_text(older + "\n\n" + newer, encoding="utf-8")
            self.assertEqual(active(directory, cap), "")

    def test_failures_aggregates_fixture_by_kind_and_path(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = journal_path(directory)
            path.parent.mkdir(parents=True)
            shutil.copyfile(ROOT / "tests/fixtures/lessons/failures.jsonl", path)
            output = self.launch(directory, "failures", "--since", "2026-03-02")
        self.assertEqual(json.loads(output), {
            "red_gate": {"count": 3, "paths": {"src/app.py": 2, "tests/test_app.py": 1}},
            "cannot_fail": {"count": 1, "paths": {"tests/test_app.py": 1}},
            "survived_mutant": {"count": 1, "paths": {"src/app.py": 1}},
            "out_of_scope": {"count": 1, "paths": {"docs/usage.md": 1}},
        })

    def test_list_includes_all_statuses_and_skips_malformed_entries(self):
        template = (
            "## L-{:03} Rule\n- Trigger: A change\n- Origin: Verification\n"
            "- Date: 2026-03-01\n- Status: {}"
        )
        entries = [template.format(i, status) for i, status in enumerate(
            ("proposed", "active", "retired"), start=1,
        )]
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = Path(directory) / ".fablify/lessons.md"
            path.parent.mkdir()
            path.write_text("\n\n".join((
                "# Project lessons", entries[0], "## L-004 Incomplete", *entries[1:],
                template.format(5, "active").replace("2026-03-01", "2026-02-30"),
            )), encoding="utf-8")
            self.assertEqual(self.launch(directory, "list"), "\n\n".join(entries) + "\n")
