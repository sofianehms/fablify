"""Propose project commands and save confirmed settings."""

import argparse
import json
from pathlib import Path
import re

from . import state
from .config import _PROFILES
from .paths import fablify_dir, open_project_text, project_root


_TOOL_TABLE = re.compile(
    r"""^[ \t]*\[[ \t]*(?:tool|"tool"|'tool')[ \t]*\.[ \t]*"""
    r"""(?:(?P<bare>pytest|ruff)|"(?P<basic>pytest|ruff)"|'(?P<literal>pytest|ruff)')[ \t]*[.\]]""",
    re.MULTILINE,
)


def _read(root, name):
    try:
        with open_project_text(root, root / name) as stream:
            return stream.read()
    except (OSError, UnicodeError):
        return ""


def detect(root):
    """Return ordered command proposals by inspecting project files."""
    tools = {next(name for name in match.groups() if name)
             for match in _TOOL_TABLE.finditer(_read(root, "pyproject.toml"))}
    tests = []
    linters = []
    if ("pytest" in tools
            or any((root / name).is_file() for name in ("pytest.ini", "conftest.py"))):
        tests.append("python -m pytest -q")
    elif (root / "tests").is_dir():
        tests.append("python -m unittest -q")

    try:
        package = json.loads(_read(root, "package.json"))
    except ValueError:
        package = None
    scripts = package.get("scripts") if isinstance(package, dict) else None
    if isinstance(scripts, dict) and isinstance(scripts.get("test"), str) and scripts["test"].strip():
        tests.append("npm test --silent")

    if re.search(r"^ *test *:(?!=)", _read(root, "Makefile"), re.MULTILINE):
        tests.append("make test")
    if (root / "go.mod").is_file():
        tests.append("go test ./...")
    if (root / "Cargo.toml").is_file():
        tests.append("cargo test")
    if "ruff" in tools:
        linters.append("ruff check {file}")
    if any(path.is_file() for path in root.glob("eslint.config.*")):
        linters.append("npx eslint {file}")

    return {"test_cmds": tests, "lint_cmds": linters}


def write(root, settings, *, force=False):
    """Merge confirmed settings into the raw configuration."""
    directory = fablify_dir(root)
    path = directory / "config.json"
    with state.locked(state.state_dir(root) / "config.json", blocking=True):
        try:
            with open_project_text(root, path) as stream:
                config = json.load(stream)
        except FileNotFoundError:
            config = {}
        if not isinstance(config, dict):
            raise ValueError("Expected a JSON object in .fablify/config.json")

        updates = {key: value for key, value in settings.items() if value is not None}
        kept = [key for key in updates if key in config and not force]
        updates = {key: value for key, value in updates.items() if key not in kept}
        if updates:
            config.update(updates)
            state.write_text(path, json.dumps(config, indent=2) + "\n", preserve_mode=True)
    return {"status": "written" if updates else "unchanged", "kept": kept}


def _command(value):
    if not value.strip():
        raise argparse.ArgumentTypeError("Expected a nonempty command")
    return value


def main(argv):
    """Print proposals or the result of saving confirmed settings."""
    parser = argparse.ArgumentParser(prog="fablify-run init")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("detect")
    writer = commands.add_parser("write")
    writer.add_argument("--test-cmd", type=_command, required=True)
    writer.add_argument("--lint-cmd", type=_command)
    writer.add_argument("--profile", choices=_PROFILES)
    writer.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    cwd = Path.cwd()
    if args.command == "detect":
        root = next((path for path in (cwd, *cwd.parents) if (path / ".git").exists()), cwd)
        result = detect(root)
    else:
        try:
            result = write(project_root(cwd), {
                "test_cmd": args.test_cmd, "lint_cmd": args.lint_cmd, "profile": args.profile,
            }, force=args.force)
        except (OSError, ValueError, RuntimeError) as error:
            print(json.dumps({"status": "error", "error": str(error)}))
            return 1
    print(json.dumps(result))
    return 0
