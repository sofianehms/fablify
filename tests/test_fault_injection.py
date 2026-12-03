import json
from pathlib import Path
import shlex
import sys
import tempfile
import unittest

from tests.helpers.hookrun import ROOT, hook_fixtures, registered_hooks, run_launcher
from tests.helpers.toyrepo import ToyRepo


class FaultInjectionTests(unittest.TestCase):
    def test_registered_hooks_fail_open(self):
        faults = ("gate", "reads", "config", "no git", "transcript", "stdin")
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            sandbox = Path(directory).resolve()
            bin_dir = sandbox / "bin"
            bin_dir.mkdir()
            (bin_dir / "python3").symlink_to(sys.executable)

            for event, matcher, hook in registered_hooks():
                module = shlex.split(hook["command"])[1]
                for fault in faults:
                    with self.subTest(module=module, fault=fault):
                        self.check_fault(sandbox, bin_dir, event, matcher, module, fault)

    def check_fault(self, sandbox, bin_dir, event, matcher, module, fault):
        repo = ToyRepo(self, parent=sandbox)
        fixtures = list(hook_fixtures(event, matcher, repo.root))
        self.assertTrue(fixtures, f"No fixture for {event} {matcher}")
        env = {
            "CLAUDE_PLUGIN_OPTION_PROFILE": "max",
            "FABLIFY_DEBUG": "0",
            "GIT_CEILING_DIRECTORIES": str(ROOT),
        }
        if fault == "config":
            # A directory is unreadable as a config file even under a privileged account.
            (repo.root / ".fablify/config.json").mkdir(parents=True)
        elif fault == "reads":
            repo.write(".fablify/config.json", json.dumps({
                "test_cmd": "python3 -c 'pass'",
                "read_guard": "ask",
            }))
        elif fault != "transcript":
            repo.configure("python3 -c 'pass'")
        if fault == "gate":
            repo.write(".fablify/state/gate.json", "{")
        if fault == "no git":
            env["PATH"] = str(bin_dir)

        for name, payload in fixtures:
            with self.subTest(fixture=name):
                session = payload["session_id"]
                if fault == "reads":
                    # Model an existing edit target before injecting the state fault.
                    if "tool_input" in payload:
                        target = Path(payload["tool_input"]["file_path"])
                        repo.write(target.relative_to(repo.root), "before\n")
                    repo.write(f".fablify/state/sessions/{session}/reads.json", "{")
                if fault == "transcript":
                    payload["transcript_path"] = str(repo.root / "missing.jsonl")
                result = run_launcher(module, payload, cwd=sandbox, env=env,
                                      raw="not JSON" if fault == "stdin" else None)
                self.assertEqual(result.returncode, 0, result.stderr)
                if result.stdout.strip():
                    response = json.loads(result.stdout)
                    self.assertIsInstance(response, dict)
                    self.assertNotEqual(response.get("decision"), "block")

        if (fault, event) in {
            ("gate", "Stop"), ("reads", "PreToolUse"), ("reads", "PostToolUse"),
        }:
            # The outer launcher fallback lacks the event cwd. Confirm the hook
            # itself handled the corrupted state in the intended repository.
            log = repo.root / ".fablify/state/errors.log"
            self.assertTrue(log.is_file(), f"{module} did not log the injected fault in the project")
            errors = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([error["type"] for error in errors],
                             ["JSONDecodeError"] * len(fixtures), errors)
