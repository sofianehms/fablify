import json
from pathlib import Path
import shlex
import shutil
import stat
import tempfile
import unittest

from tests.helpers.hookrun import ROOT, hook_fixtures, registered_hooks, run_launcher
from tests.helpers.toyrepo import ToyRepo


def snapshot(sandbox, allowed_state):
    entries = {}
    for path in sandbox.rglob("*"):
        if path.is_relative_to(allowed_state):
            continue
        info = path.lstat()
        if path.is_symlink():
            contents = path.readlink()
        elif path.is_file():
            contents = (info.st_mtime_ns, path.read_bytes())
        else:
            contents = None
        entries[path.relative_to(sandbox)] = (stat.S_IMODE(info.st_mode), contents)
    return entries


class InstallFootprintTests(unittest.TestCase):
    def test_replaying_all_fixtures_keeps_writes_in_project_state(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            sandbox = Path(directory).resolve()
            repo = ToyRepo(self, parent=sandbox)
            plugin = sandbox / "plugin"
            for name in ("scripts", "skills"):
                shutil.copytree(ROOT / name, plugin / name, ignore=shutil.ignore_patterns("__pycache__"))

            env = {
                "GIT_OPTIONAL_LOCKS": "0",
                "CLAUDE_PLUGIN_OPTION_PROFILE": "max",
                "FABLIFY_DEBUG": "0",
            }
            for key, name in (("HOME", "home"), ("TMPDIR", "tmp"), ("CLAUDE_PLUGIN_DATA", "data")):
                path = sandbox / name
                path.mkdir()
                env[key] = str(path)

            repo.write("example.txt", "before\n")
            repo.write("test_example.py", "import unittest\n\n"
                       "class ExampleTest(unittest.TestCase):\n"
                       "    def test_example(self):\n"
                       "        self.assertTrue(True)\n")
            repo.commit()
            repo.write("example.py", "value = 1\n")
            with (repo.root / "test_example.py").open("a", encoding="utf-8") as stream:
                stream.write("\n")
            repo.write(".fablify/config.json", json.dumps({
                "test_cmd": "python3 -B -m unittest",
                "lint_cmd": "python3 -B -c 'pass' {file}",
                "can_fail": {"run_cmd": "python3 -B -m unittest {modules}"},
            }))

            before = snapshot(sandbox, repo.root / ".fablify")
            replayed = set()
            for event, matcher, hook in registered_hooks():
                module = shlex.split(hook["command"])[1]
                for name, payload in hook_fixtures(event, matcher, repo.root):
                    with self.subTest(module=module, fixture=name):
                        result = run_launcher(module, payload, root=plugin, env=env, cwd=repo.root)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        if result.stdout.strip():
                            self.assertIsInstance(json.loads(result.stdout), dict)
                        replayed.add(name)
            self.assertEqual(replayed, {path.stem for path in (ROOT / "tests/fixtures/hooks").glob("*.json")})
            state = repo.root / ".fablify/state"
            errors = state / "errors.log"
            self.assertFalse(errors.exists(), errors.read_text() if errors.exists() else "")
            gate = json.loads((state / "gate.json").read_text(encoding="utf-8"))
            self.assertIn("test_example.py passes on the previous code", gate.get("can_fail_warning", ""))
            self.assertEqual(list(Path(env["CLAUDE_PLUGIN_DATA"]).iterdir()), [])
            self.assertEqual(list(Path(env["TMPDIR"]).glob("fablify-*")), [])
            worktrees = repo.git("worktree", "list", "--porcelain").splitlines()
            self.assertEqual([line for line in worktrees if line.startswith("worktree ")],
                             [f"worktree {repo.root}"])
            after = snapshot(sandbox, repo.root / ".fablify")
            self.assertEqual(set(after), set(before), "Paths were added or removed outside .fablify/")
            changed = [path for path in before if before[path] != after[path]]
            self.assertEqual(changed, [], "Paths were modified outside .fablify/")
