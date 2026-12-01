import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.fablify import config
from tests.helpers.hookrun import ROOT


OPTION = "CLAUDE_PLUGIN_OPTION_PROFILE"
FIXTURES = ROOT / "tests" / "fixtures" / "config"


def expected_profile(name, block_first, mutation, in_stop_gate, auto, best_of, default_n, guard):
    return {
        "profile": name,
        "test_cmd": None,
        "lint_cmd": None,
        "stop_gate": {"enabled": True, "timeout_s": 300, "max_blocks": 3},
        "can_fail": {
            "enabled": True,
            "test_globs": ["tests/**", "**/*_test.*", "**/*.test.*", "**/test_*.*"],
            "run_cmd": None,
            "block_first": block_first,
        },
        "mutation": {
            "enabled": mutation, "in_stop_gate": in_stop_gate, "max_mutants": 5, "budget_s": 120,
        },
        "read_guard": guard,
        "tdd": {"strict": False, "red_window_s": 900},
        "scope": {"from_plan": True, "extra_allow": []},
        "lessons": {"max_chars": 2000},
        "review": {"model": "sonnet", "max_rounds": 2, "auto": auto},
        "best_of": {"enabled": best_of, "default_n": default_n, "max_n": 3},
        "execute": {"subagent": False},
    }


PROFILES = {
    "lean": expected_profile("lean", False, False, False, "on_demand", False, 2, "warn"),
    "balanced": expected_profile("balanced", True, True, False, "on_repeated_red", True, 2, "warn"),
    "max": expected_profile("max", True, True, True, "before_plan_end", True, 3, "ask"),
}


class ConfigTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / ".fablify" / "config.json"
        self.path.parent.mkdir()
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(OPTION, None)

    def use_fixture(self, name):
        shutil.copyfile(FIXTURES / name, self.path)

    def write_config(self, value):
        self.path.write_text(json.dumps(value), encoding="utf-8")

    def show(self):
        result = subprocess.run(
            [str(ROOT / "scripts" / "fablify-run"), "config", "show"],
            cwd=self.root,
            env={
                **os.environ,
                "FABLIFY_NO_NETWORK": "1",
                "GIT_CEILING_DIRECTORIES": str(ROOT),
            },
            capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_show_defaults_to_complete_balanced_profile(self):
        self.assertEqual(self.show(), {"config": PROFILES["balanced"], "warnings": []})

    def test_profile_tables(self):
        for name, expected in PROFILES.items():
            with self.subTest(profile=name):
                self.write_config({"profile": name})
                self.assertEqual(config.load_config(self.root), (expected, []))

    def test_unknown_keys_are_ignored(self):
        self.use_fixture("unknown_key.json")
        effective, warnings = config.load_config(self.root)
        self.assertEqual(effective, PROFILES["balanced"])
        self.assertEqual(warnings, [
            "Unknown configuration key: unknown",
            "Unknown configuration key: stop_gate.unknown",
        ])

    def test_wrong_timeout_type_keeps_default(self):
        self.use_fixture("bad_type.json")
        self.assertEqual(config.load_config(self.root), (
            PROFILES["balanced"], ["Invalid value for stop_gate.timeout_s"],
        ))

    def test_deep_overrides_and_upper_caps(self):
        self.use_fixture("valid.json")
        expected = {
            **PROFILES["max"],
            "test_cmd": "python3 -m unittest",
            "stop_gate": {"enabled": True, "timeout_s": 540, "max_blocks": 7},
            "scope": {"from_plan": True, "extra_allow": ["docs/**"]},
        }
        self.assertEqual(self.show(), {"config": expected, "warnings": []})

    def test_lower_block_cap_and_best_of_limit(self):
        self.write_config({"stop_gate": {"max_blocks": 0}, "best_of": {"max_n": 1}})
        effective, warnings = config.load_config(self.root)
        self.assertEqual(effective["stop_gate"]["max_blocks"], 1)
        self.assertEqual(effective["best_of"], {"enabled": True, "max_n": 1, "default_n": 1})
        self.assertEqual(warnings, [])

    def test_broken_json_keeps_selected_profile(self):
        self.use_fixture("broken.json")
        os.environ[OPTION] = "lean"
        self.assertEqual(self.show(), {
            "config": PROFILES["lean"], "warnings": ["Unable to read .fablify/config.json"],
        })

    def test_unreadable_file_and_invalid_root_object(self):
        for content in (b"\xff", b"[]"):
            with self.subTest(content=content):
                self.path.write_bytes(content)
                effective, warnings = config.load_config(self.root)
                self.assertEqual(effective, PROFILES["balanced"])
                self.assertEqual(len(warnings), 1)

    def test_profile_precedence_and_hook_environment(self):
        self.assertIsNone(config.plugin_option("profile"))
        os.environ[OPTION] = "lean"
        self.assertEqual(config.plugin_option("profile"), "lean")
        self.assertEqual(self.show(), {"config": PROFILES["lean"], "warnings": []})
        self.write_config({"profile": "max"})
        self.assertEqual(self.show(), {"config": PROFILES["max"], "warnings": []})

    def test_invalid_values_preserve_profile_defaults(self):
        os.environ[OPTION] = "lean"
        self.write_config({
            "profile": [],
            "read_guard": "always",
            "can_fail": {"test_globs": [False]},
            "mutation": {"max_mutants": True},
            "review": {"auto": "always"},
            "test_cmd": False,
            "scope": None,
            "tdd": {"red_window_s": -1},
        })
        effective, warnings = config.load_config(self.root)
        self.assertEqual(effective, PROFILES["lean"])
        self.assertEqual(len(warnings), 8)
        os.environ[OPTION] = "unknown"
        self.path.unlink()
        self.assertEqual(config.load_config(self.root), (
            PROFILES["balanced"], ["Invalid plugin option for profile"],
        ))

    def test_manifest_declares_profile_choices_and_default(self):
        manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        option = manifest["userConfig"]["profile"]
        self.assertEqual(option["type"], "string")
        self.assertEqual(option["options"], list(PROFILES))
        self.assertEqual(option["default"], "balanced")
