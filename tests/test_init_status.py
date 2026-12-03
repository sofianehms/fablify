from contextlib import redirect_stdout
import io
import json
import os
import subprocess
import unittest
from unittest.mock import patch

from scripts.fablify import init
from tests.helpers.hookrun import ROOT
from tests.helpers.toyrepo import ToyRepo


class InitStatusTests(unittest.TestCase):
    def setUp(self):
        self.repo = ToyRepo(self)

    def cli(self, *args, code=0, options=None):
        env = {**os.environ, "FABLIFY_DEBUG": "1", **(options or {})}
        if options is None:
            env.pop("CLAUDE_PLUGIN_OPTION_PROFILE", None)
        result = subprocess.run(
            [str(ROOT / "scripts/fablify-run"), *args],
            cwd=self.repo.root, env=env, text=True, capture_output=True, timeout=5,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def test_detect_node(self):
        self.repo.write("package.json", '{"scripts":{"test":"touch ran"}}')
        self.assertEqual(json.loads(self.cli("init", "detect")), {
            "test_cmds": ["npm test --silent"], "lint_cmds": [],
        })
        self.assertFalse((self.repo.root / "ran").exists())

    def test_detect_make(self):
        self.repo.write("Makefile", ".PHONY: test unit\ntest: unit\n\ttouch ran\nunit:\n")
        self.assertEqual(json.loads(self.cli("init", "detect"))["test_cmds"], ["make test"])
        self.assertFalse((self.repo.root / "ran").exists())

    def test_detect_no_tooling(self):
        self.assertEqual(json.loads(self.cli("init", "detect")), {
            "test_cmds": [], "lint_cmds": [],
        })

    def test_detect_python_and_order(self):
        self.repo.write("tests/test_example.py", "raise RuntimeError('Unexpected import')\n")
        self.assertEqual(json.loads(self.cli("init", "detect"))["test_cmds"], ["python -m unittest -q"])
        self.repo.write("pyproject.toml", "[tool.pytest.ini_options]\n[tool.ruff.lint]\n")
        self.repo.write("package.json", '{"scripts":{"test":"exit 1"}}')
        self.repo.write("Makefile", "test:\n")
        for marker in ("go.mod", "Cargo.toml", "eslint.config.js"):
            self.repo.write(marker, "")
        self.assertEqual(json.loads(self.cli("init", "detect")), {
            "test_cmds": ["python -m pytest -q", "npm test --silent", "make test",
                          "go test ./...", "cargo test"],
            "lint_cmds": ["ruff check {file}", "npx eslint {file}"],
        })

    def test_detect_never_starts_a_process(self):
        self.repo.write("conftest.py", "raise RuntimeError('Unexpected import')\n")
        self.repo.write("package.json", '{"scripts":{"test":"touch ran"}}')
        with patch("pathlib.Path.cwd", return_value=self.repo.root), \
                patch("subprocess.Popen", side_effect=AssertionError("Unexpected subprocess")), \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(init.main(["detect"]), 0)
        self.assertEqual(json.loads(output.getvalue())["test_cmds"],
                         ["python -m pytest -q", "npm test --silent"])
        self.assertFalse((self.repo.root / "ran").exists())

    def test_detect_quoted_tool_tables(self):
        self.repo.write("pyproject.toml", """[tool."pytest".ini_options]
['tool' . 'ruff' . lint]
""")
        self.assertEqual(json.loads(self.cli("init", "detect")), {
            "test_cmds": ["python -m pytest -q"],
            "lint_cmds": ["ruff check {file}"],
        })

    def test_write_creates_config_and_state_ignore(self):
        self.cli("init", "write", "--test-cmd", "make test", "--profile", "max")
        path = self.repo.root / ".fablify"
        self.assertEqual(json.loads((path / "config.json").read_text()), {
            "test_cmd": "make test", "profile": "max",
        })
        self.assertEqual((path / "state/.gitignore").read_text(), "*\n")

    def test_write_merges_and_requires_force_to_replace(self):
        initial = {"test_cmd": "make test", "other": {"keep": True}}
        path = self.repo.write(".fablify/config.json", json.dumps(initial))
        args = ("init", "write", "--test-cmd", "npm test --silent",
                "--lint-cmd", "npx eslint {file}")
        self.assertEqual(json.loads(self.cli(*args))["kept"], ["test_cmd"])
        self.assertEqual(json.loads(path.read_text()), {**initial, "lint_cmd": "npx eslint {file}"})
        self.cli(*args, "--force")
        self.assertEqual(json.loads(path.read_text()), {
            **initial, "test_cmd": "npm test --silent", "lint_cmd": "npx eslint {file}",
        })

    def test_write_rejects_malformed_config_even_with_force(self):
        path = self.repo.write(".fablify/config.json", "{")
        self.cli("init", "write", "--test-cmd", "make test", "--force", code=1)
        self.assertEqual(path.read_text(), "{")

    def test_status_text_shows_profile_command_and_current_step(self):
        self.repo.write(".fablify/config.json", json.dumps({
            "profile": "lean", "test_cmd": "make test", "unknown": True,
        }))
        plan = (ROOT / "tests/fixtures/plans/valid.md").read_text()
        self.repo.write(".fablify/plans/example.md", plan.replace("- [ ] S1:", "- [x] S1:"))
        self.repo.write(".fablify/state/active-plan.json", '{"slug":"example"}')
        report = self.cli("status", "--text")
        for line in ("Profile: lean (config)", "Test command: make test", "Active plan: example",
                     "Current step: S2 Add a check.", "Unknown configuration key: unknown"):
            self.assertIn(line, report)

    def test_status_without_configuration(self):
        report = json.loads(self.cli("status"))
        self.assertEqual(report, {
            "profile": "balanced", "profile_source": "default", "test_cmd": None,
            "last_green": None, "last_red": None, "consecutive_blocks": 0,
            "active_plan": None, "current_step": None, "active_lessons": 0,
            "proposed_lessons": 0, "open_followups": 0, "warnings": [],
        })
        self.assertIn("Current step: none", self.cli("status", "--text"))
        self.assertFalse((self.repo.root / ".fablify").exists())

    def test_status_reports_gate_lessons_and_followups(self):
        gate = {"last_green": "2026-01-01", "last_red": "2026-01-02", "consecutive_blocks": 2}
        self.repo.write(".fablify/state/gate.json", json.dumps(gate))
        self.repo.write(".fablify/lessons.md", "\n\n".join(
            f"## L-00{i} Example\n- Trigger: Example\n- Origin: Example\n"
            f"- Date: 2026-01-01\n- Status: {status}"
            for i, status in enumerate(("proposed", "active", "active", "retired"), 1)
        ))
        self.repo.write(".fablify/followups.md",
                        "# Follow-ups\n- 2026-01-01 [example] Check output (example.py)\n"
                        "- [ ] Check input\n- [x] Check file\n")
        report = json.loads(self.cli("status", options={"CLAUDE_PLUGIN_OPTION_PROFILE": "max"}))
        for key, value in {
            **gate, "profile": "max", "profile_source": "plugin_option",
            "active_lessons": 2, "proposed_lessons": 1, "open_followups": 2,
        }.items():
            self.assertEqual(report[key], value, key)

    def test_status_rejects_symlinked_project_snapshots(self):
        other = ToyRepo(self)
        for name, payload, field, default in (
            ("config.json", {"test_cmd": "external"}, "test_cmd", None),
            ("state/gate.json", {"last_green": "external"}, "last_green", None),
            ("state/active-plan.json", {"slug": "example"}, "active_plan", None),
        ):
            target = other.write(name, json.dumps(payload))
            entry = self.repo.root / ".fablify" / name
            entry.parent.mkdir(parents=True, exist_ok=True)
            entry.symlink_to(target)
            if field == "active_plan":
                plan = (ROOT / "tests/fixtures/plans/valid.md").read_text()
                self.repo.write(".fablify/plans/example.md", plan)
            with self.subTest(name=name):
                report = json.loads(self.cli("status"))
                self.assertEqual(report[field], default)
                self.assertTrue(report["warnings"])
            entry.unlink()

    def test_status_preserves_other_fields_when_gate_snapshot_is_unavailable(self):
        self.repo.write(".fablify/config.json", '{"test_cmd":"make test"}')
        for content in ("{", "[]"):
            with self.subTest(content=content):
                self.repo.write(".fablify/state/gate.json", content)
                report = json.loads(self.cli("status"))
                self.assertEqual(report["test_cmd"], "make test")
                self.assertIsNone(report["last_green"])
                self.assertIsNone(report["last_red"])
                self.assertEqual(report["consecutive_blocks"], 0)
                self.assertEqual(report["warnings"], ["Unable to read .fablify/state/gate.json"])
