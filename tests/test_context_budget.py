import json
from pathlib import Path
import tempfile
import unittest

from scripts.fablify.config import load_config
from scripts.fablify.frontmatter import parse_frontmatter
from scripts.fablify.session_start import CORE_PATH
from tests.helpers.hookrun import ROOT, run_launcher
from tests.test_frontmatter import metadata_paths


class ContextBudgetTests(unittest.TestCase):
    def test_thirty_active_lessons_fit_configured_cap_as_whole_entries(self):
        entries = [
            f"## L-{day:03} Rule {day}\n"
            f"- Trigger: A change\n- Origin: Verification\n"
            f"- Date: 2026-04-{day:02}\n- Status: active"
            for day in range(1, 31)
        ]
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            settings = Path(directory) / ".fablify"
            settings.mkdir()
            (settings / "lessons.md").write_text("\n\n".join(entries), encoding="utf-8")
            expected = "\n\n".join(["Project lessons", *entries[-1:-4:-1]])
            (settings / "config.json").write_text(
                json.dumps({"lessons": {"max_chars": len(expected)}}), encoding="utf-8",
            )
            config, _ = load_config(directory)
            result = run_launcher(
                "session_start", {"cwd": directory, "source": "startup"},
                env={"GIT_CEILING_DIRECTORIES": str(ROOT)},
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        context = json.loads(result.stdout)
        _, core = parse_frontmatter(CORE_PATH.read_text(encoding="utf-8"))
        injected = context["hookSpecificOutput"]["additionalContext"].removeprefix(core + "\n\n")
        self.assertLessEqual(len(injected), config["lessons"]["max_chars"])
        self.assertEqual(injected, expected)

    def test_permanent_context_budget(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            config, _ = load_config(directory)
        _, core = parse_frontmatter(CORE_PATH.read_text(encoding="utf-8"))
        total = len(core) + config["lessons"]["max_chars"]

        skills, agents = metadata_paths()
        for path in skills + agents:
            fields, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
            if path in skills and fields.get("disable-model-invocation") is True:
                continue
            total += len(fields["description"])

        self.assertLessEqual(total, 6000, "Permanent context exceeds the 1,500-token estimate")
