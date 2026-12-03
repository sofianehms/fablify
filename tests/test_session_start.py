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

    def _plan(self, directory, text):
        project = Path(directory)
        state = project / ".fablify/state"
        state.mkdir(parents=True)
        (state / "active-plan.json").write_text(json.dumps({
            "slug": "example",
            "base_head": "a" * 40,
        }), encoding="utf-8")
        path = project / ".fablify/plans/example.md"
        path.parent.mkdir()
        path.write_text(text, encoding="utf-8")
        return path

    def _start(self, directory, source):
        result = run_launcher(
            "session_start",
            {**self.event, "cwd": directory, "source": source},
            env={"GIT_CEILING_DIRECTORIES": str(ROOT)},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_only_active_lessons_are_injected_for_every_source(self):
        examples = (
            "## L-001 Apply the active rule\n"
            "- Trigger: A failing check\n- Origin: Verification\n"
            "- Date: 2026-03-01\n- Status: active"
        )
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = Path(directory) / ".fablify/lessons.md"
            path.parent.mkdir()
            path.write_text("\n\n".join((
                examples,
                examples.replace("L-001", "L-002").replace("active", "proposed"),
                examples.replace("L-001", "L-003").replace("active", "retired"),
            )), encoding="utf-8")
            for source in ("startup", "resume", "clear", "compact"):
                with self.subTest(source=source):
                    self.assertEqual(
                        self._start(directory, source),
                        self.core + "\n\nProject lessons\n\n" + examples,
                    )

    def test_cross_project_lesson_symlinks_preserve_core(self):
        for link in (".fablify", ".fablify/lessons.md"):
            with self.subTest(link=link), tempfile.TemporaryDirectory(dir=ROOT) as directory:
                project = Path(directory) / "project"
                sibling = Path(directory) / "sibling"
                external = sibling / ".fablify/lessons.md"
                external.parent.mkdir(parents=True)
                external.write_text(
                    "## L-001 Sibling rule\n- Trigger: A change\n- Origin: Verification\n"
                    "- Date: 2026-03-01\n- Status: active\n", encoding="utf-8",
                )
                local = project / link
                local.parent.mkdir(parents=True)
                local.symlink_to(sibling / link)
                self.assertEqual(self._start(str(project), "startup"), self.core)

    def test_malformed_lessons_preserve_core(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = Path(directory) / ".fablify/lessons.md"
            path.parent.mkdir()
            for content in (
                b"## L-001 A partial lesson\n- Status: active\n",
                b"\xff",
            ):
                with self.subTest(content=content):
                    path.write_bytes(content)
                    self.assertEqual(self._start(directory, "startup"), self.core)

    def test_anchor_on_compact_and_resume_only(self):
        template = (ROOT / "tests/fixtures/plans/valid.md").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            self._plan(directory, template.replace("- [ ] S1:", "- [x] S1:"))
            for source in ("compact", "resume"):
                with self.subTest(source=source):
                    anchor = self._start(directory, source).removeprefix(self.core + "\n\n")
                    self.assertTrue(anchor.startswith("Active plan\n"))
                    self.assertIn("Make the example predictable.", anchor)
                    self.assertIn("Current step: S2: Add a check.", anchor)
            for source in ("startup", "clear"):
                with self.subTest(source=source):
                    self.assertEqual(self._start(directory, source), self.core)

    def test_fifty_step_anchor_fits_budget(self):
        template = (ROOT / "tests/fixtures/plans/valid.md").read_text(encoding="utf-8")
        steps = "".join(
            f"- [ ] S{index}: {'long step ' * 150}(verify: true)\n"
            for index in range(1, 51)
        )
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            self._plan(directory, template.split("## Steps")[0] + "## Steps\n" + steps)
            anchor = self._start(directory, "compact").removeprefix(self.core + "\n\n")
            self.assertTrue(anchor.startswith("Active plan\n"))
            self.assertIn("Current step: S1:", anchor)
            self.assertLessEqual(len(anchor), 1200)

    def test_deleted_or_invalid_plan_logs_error_and_preserves_core(self):
        for text, error in ((None, "FileNotFoundError"), ("Invalid\n", "ValueError")):
            with self.subTest(error=error), tempfile.TemporaryDirectory(dir=ROOT) as directory:
                path = self._plan(directory, text or "")
                if text is None:
                    path.unlink()
                self.assertEqual(self._start(directory, "compact"), self.core)
                log = Path(directory) / ".fablify/state/errors.log"
                record = json.loads(log.read_text(encoding="utf-8"))
                self.assertEqual(record["hook"], "session_start")
                self.assertEqual(record["type"], error)

    def test_core_size(self):
        self.assertTrue(self.core.strip())
        self.assertLessEqual(len(self.core.splitlines()), 60)
        self.assertLessEqual(len(self.core), 2200)
