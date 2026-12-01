import json
from pathlib import Path
import shutil
import tempfile
import unittest

from scripts.fablify.session_start import CORE_PATH
from tests.helpers.hookrun import ROOT, run_in_process, run_launcher


class SessionStartTests(unittest.TestCase):
    def setUp(self):
        self.core = CORE_PATH.read_text(encoding="utf-8").split("---\n", 2)[2]
        self.event = json.loads(
            (ROOT / "tests/fixtures/hooks/session_start_startup.json").read_text(encoding="utf-8")
        )
        self.event["cwd"] = str(ROOT)

    def test_hook_registration(self):
        manifest = json.loads((ROOT / "hooks/hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["hooks"]["SessionStart"], [{
            "matcher": "startup|resume|clear|compact",
            "hooks": [{
                "type": "command",
                "command": '"${CLAUDE_PLUGIN_ROOT}/scripts/fablify-run" session_start',
                "timeout": 10,
            }],
        }])

    def test_core_for_every_source_under_one_second(self):
        for source in ("startup", "resume", "clear", "compact"):
            with self.subTest(source=source):
                output, duration = run_in_process("session_start", {**self.event, "source": source})
                self.assertEqual(json.loads(output)["hookSpecificOutput"], {
                    "hookEventName": "SessionStart",
                    "additionalContext": self.core,
                })
                self.assertLess(duration, 1)

    def test_invalid_configuration_warns_and_injects_through_launcher(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            config_dir = Path(directory) / ".fablify"
            config_dir.mkdir()
            (config_dir / "config.json").write_text("{", encoding="utf-8")
            result = run_launcher(
                "session_start",
                {**self.event, "cwd": directory},
                env={"GIT_CEILING_DIRECTORIES": str(ROOT)},
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertIn("Unable to read .fablify/config.json", output["systemMessage"])
        self.assertEqual(output["hookSpecificOutput"]["additionalContext"], self.core)

    def test_installed_launcher_injects_core(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            sandbox = Path(directory)
            plugin = sandbox / ".claude/plugins/cache/fablify/fablify/0.1.0"
            shutil.copytree(ROOT / "scripts", plugin / "scripts")
            bundled_core = plugin / CORE_PATH.relative_to(ROOT)
            bundled_core.parent.mkdir(parents=True)
            shutil.copy2(CORE_PATH, bundled_core)
            project = sandbox / "project"
            project.mkdir()
            for source in ("startup", "resume", "clear", "compact"):
                with self.subTest(source=source):
                    result = run_launcher(
                        "session_start",
                        {**self.event, "cwd": str(project), "source": source},
                        root=plugin,
                        cwd=project,
                        env={"GIT_CEILING_DIRECTORIES": str(sandbox)},
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout), {
                        "hookSpecificOutput": {
                            "hookEventName": "SessionStart",
                            "additionalContext": self.core,
                        },
                    })

    def test_core_size(self):
        self.assertTrue(self.core.strip())
        self.assertLessEqual(len(self.core.splitlines()), 60)
        self.assertLessEqual(len(self.core), 2200)
