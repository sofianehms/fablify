"""Load the effective project configuration and report ignored settings."""

from copy import deepcopy
import json
import os
from pathlib import Path

from .paths import fablify_dir, project_root
from .state import read_project_json


_COMMON = {
    "test_cmd": None,
    "lint_cmd": None,
    "stop_gate": {"enabled": True, "timeout_s": 300, "max_blocks": 3},
    "can_fail": {
        "enabled": True,
        "test_globs": ["tests/**", "**/*_test.*", "**/*.test.*", "**/test_*.*"],
        "run_cmd": None,
    },
    "mutation": {"max_mutants": 5, "budget_s": 120},
    "tdd": {"strict": False, "red_window_s": 900},
    "scope": {"from_plan": True, "extra_allow": []},
    "lessons": {"max_chars": 2000},
    "review": {"model": "sonnet", "max_rounds": 2},
    "best_of": {"max_n": 3},
    "execute": {"subagent": False},
}

_PROFILES = {
    "lean": {
        "can_fail": {"block_first": False},
        "mutation": {"enabled": False, "in_stop_gate": False},
        "review": {"auto": "on_demand"},
        "best_of": {"enabled": False, "default_n": 2},
        "read_guard": "warn",
    },
    "balanced": {
        "can_fail": {"block_first": True},
        "mutation": {"enabled": True, "in_stop_gate": False},
        "review": {"auto": "on_repeated_red"},
        "best_of": {"enabled": True, "default_n": 2},
        "read_guard": "warn",
    },
    "max": {
        "can_fail": {"block_first": True},
        "mutation": {"enabled": True, "in_stop_gate": True},
        "review": {"auto": "before_plan_end"},
        "best_of": {"enabled": True, "default_n": 3},
        "read_guard": "ask",
    },
}

_CHOICES = {
    "read_guard": ("off", "warn", "ask"),
    "review.auto": ("on_demand", "on_repeated_red", "before_plan_end"),
}


def plugin_option(key):
    """Read an option from the hook environment."""
    return os.environ.get(f"CLAUDE_PLUGIN_OPTION_{key.upper()}")


def _read_overrides(root, warnings):
    try:
        overrides = read_project_json(root, fablify_dir(root) / "config.json", {})
    except (OSError, ValueError, RuntimeError, TypeError):
        warnings.append("Unable to read .fablify/config.json")
        return {}
    if not isinstance(overrides, dict):
        warnings.append("Expected a JSON object in .fablify/config.json")
        return {}
    return overrides


def _select_profile(overrides, warnings):
    if "profile" in overrides:
        profile = overrides.pop("profile")
        if isinstance(profile, str) and profile in _PROFILES:
            return profile, "config"
        warnings.append("Invalid value for profile in .fablify/config.json")

    profile = plugin_option("profile")
    if profile in _PROFILES:
        return profile, "plugin_option"
    if profile is not None:
        warnings.append("Invalid plugin option for profile")
    return "balanced", "default"


def _valid_value(value, default, key):
    if key in _CHOICES:
        return value in _CHOICES[key]
    if default is None:
        return value is None or isinstance(value, str) and bool(value.strip())
    if type(value) is not type(default):
        return False
    if isinstance(default, list):
        return all(isinstance(item, str) and item.strip() for item in value)
    if type(default) is int:
        return key == "stop_gate.max_blocks" or value > 0
    if isinstance(default, str):
        return bool(value.strip())
    return True


def _merge(config, overrides, warnings, prefix=""):
    for key, value in overrides.items():
        name = f"{prefix}{key}"
        if key not in config:
            warnings.append(f"Unknown configuration key: {name}")
            continue
        default = config[key]
        if isinstance(default, dict) and isinstance(value, dict):
            _merge(default, value, warnings, f"{name}.")
        elif _valid_value(value, default, name):
            config[key] = value
        else:
            warnings.append(f"Invalid value for {name}")


def _apply_caps(config):
    stop_gate = config["stop_gate"]
    stop_gate["timeout_s"] = min(stop_gate["timeout_s"], 540)
    stop_gate["max_blocks"] = max(1, min(stop_gate["max_blocks"], 7))
    best_of = config["best_of"]
    best_of["max_n"] = min(best_of["max_n"], 3)
    best_of["default_n"] = min(best_of["default_n"], best_of["max_n"])


def load_config(root):
    """Return the effective configuration and any warnings."""
    config, warnings, _ = load_config_with_source(root)
    return config, warnings


def load_config_with_source(root):
    """Return the effective configuration, warnings, and profile source."""
    warnings = []
    overrides = _read_overrides(root, warnings)
    profile, source = _select_profile(overrides, warnings)
    config = deepcopy(_COMMON)
    config["profile"] = profile
    for key, value in _PROFILES[profile].items():
        if isinstance(value, dict):
            config[key].update(value)
        else:
            config[key] = value
    _merge(config, overrides, warnings)
    _apply_caps(config)
    return config, warnings, source


def main(argv):
    """Print the effective configuration for the current project."""
    if argv in (["show", "-h"], ["show", "--help"]):
        print("usage: fablify-run config show\n\nPrint the effective project configuration as JSON.")
        return
    if argv != ["show"]:
        raise ValueError("Usage: fablify-run config show")
    config, warnings = load_config(project_root(Path.cwd()))
    print(json.dumps({"config": config, "warnings": warnings}))
