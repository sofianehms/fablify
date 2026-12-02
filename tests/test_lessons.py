import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.fablify.journal import journal_path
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
