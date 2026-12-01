import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts.fablify import stop_gate
from tests.helpers.hookrun import ROOT, run_launcher
from tests.helpers.toyrepo import ToyRepo


TRANSCRIPTS = ROOT / "tests" / "fixtures" / "transcripts"


TOY_TEST = """\
import pathlib
import unittest


class ProjectTests(unittest.TestCase):
    def test_project(self):
        counter = pathlib.Path(".fablify/runs")
        count = int(counter.read_text()) if counter.exists() else 0
        counter.write_text(str(count + 1))
        mode = pathlib.Path("mode.txt").read_text()
        if mode == "red":
            for number in range(100):
                print(f"output line {number}")
        self.assertEqual(mode, "green")
"""


class StopGateTests(unittest.TestCase):
    def setUp(self):
        self.repo = ToyRepo(self)
        self.repo.write(".gitignore", "__pycache__/\n")
        self.repo.write("test_project.py", TOY_TEST)
        self.repo.write("mode.txt", "green")
        self.revision = self.repo.commit()
        # Keep the configured command portable when only python3 is on PATH.
        python = self.repo.write(
            ".fablify/bin/python", f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n',
        )
        python.chmod(0o755)
        self.path = os.pathsep.join((str(python.parent), os.environ.get("PATH", os.defpath)))
        self.repo.configure("python -m unittest")
        self.event = {
            "cwd": str(self.repo.root),
            "session_id": "test-session",
            "transcript_path": "unused.jsonl",
            "stop_hook_active": False,
        }

    def stop(self, active=False, **event):
        result = run_launcher(
            "stop_gate", {**self.event, "stop_hook_active": active, **event},
            env={"PATH": self.path},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout) if result.stdout else None

    def runs(self):
        path = self.repo.root / ".fablify/runs"
        return int(path.read_text()) if path.exists() else 0

    def test_hook_registration(self):
        hooks = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]
        self.assertEqual(hooks["Stop"], [{"hooks": [{
            "type": "command",
            "command": '"${CLAUDE_PLUGIN_ROOT}/scripts/fablify-run" stop_gate',
            "timeout": 600,
        }]}])

    def test_red_blocks_with_delimited_excerpt(self):
        self.repo.write("mode.txt", "red")
        response = self.stop()
        self.assertEqual(response["decision"], "block")
        reason = response["reason"]
        self.assertIn("python -m unittest", reason)
        self.assertIn("code 1", reason)
        excerpt = reason.split("<<<FABLIFY_OUTPUT test output\n")[1].split("\nFABLIFY_OUTPUT>>>")[0]
        self.assertLessEqual(len(excerpt.splitlines()), 60)
        self.assertIn("output line 99", excerpt)
        self.assertNotIn("output line 0\n", excerpt)
        self.assertEqual(self.runs(), 1)

    def test_green_skips_unchanged_worktree_and_rechecks_edits(self):
        self.assertIsNone(self.stop())
        self.assertEqual(self.runs(), 1)
        gate = json.loads((self.repo.root / ".fablify/state/gate.json").read_text())
        self.assertEqual(gate["last_green_head"], self.revision)
        self.assertEqual(gate["consecutive_blocks"], 0)
        self.assertIsNone(self.stop())
        self.assertEqual(self.runs(), 1)
        self.repo.write("notes.txt", "new")
        self.assertIsNone(self.stop())
        self.assertEqual(self.runs(), 2)

    def test_fourth_attempt_warns_after_three_blocks(self):
        self.repo.write("mode.txt", "red")
        for attempt in range(3):
            self.repo.write("notes.txt", str(attempt))
            self.assertEqual(self.stop(active=attempt > 0)["decision"], "block")
        self.repo.write("notes.txt", "fourth attempt")
        self.assertEqual(self.stop(active=True), {
            "systemMessage": "verification unresolved after 3 attempts",
        })
        self.assertEqual(self.runs(), 3)
        self.assertEqual(self.stop()["decision"], "block")
        self.assertEqual(self.runs(), 4)

    def test_active_unchanged_red_warns_without_rerunning(self):
        self.repo.write("mode.txt", "red")
        self.assertEqual(self.stop()["decision"], "block")
        response = self.stop(active=True)
        self.assertEqual(set(response), {"systemMessage"})
        self.assertIn("Files have not changed", response["systemMessage"])
        self.assertEqual(self.runs(), 1)

    def test_timeout_warns_without_blocking(self):
        self.repo.configure('python -c "import time; time.sleep(5)"', timeout_s=1)
        response = self.stop()
        self.assertEqual(set(response), {"systemMessage"})
        self.assertIn("timed out after 1 s", response["systemMessage"])

    def test_missing_command_warns_without_blocking(self):
        self.repo.configure("./missing-test-command")
        response = self.stop()
        self.assertEqual(set(response), {"systemMessage"})
        self.assertIn("not found", response["systemMessage"])

    def test_real_exit_127_blocks(self):
        self.repo.configure('python -c "raise SystemExit(127)"')
        response = self.stop()
        self.assertEqual(response["decision"], "block")
        self.assertIn("code 127", response["reason"])

    def test_no_test_command_or_disabled_gate_skips_verification(self):
        for command, enabled in ((None, True), ("python -m unittest", False)):
            with self.subTest(command=command, enabled=enabled):
                self.repo.configure(command, enabled=enabled)
                with patch.object(stop_gate.gitutil, "fingerprint") as fingerprint:
                    self.assertIsNone(stop_gate.handle(self.event))
                    fingerprint.assert_not_called()
                self.assertIsNone(self.stop())
                self.assertEqual(self.runs(), 0)

    def test_unproven_claim_blocks_once_without_test_command(self):
        self.repo.configure()
        path = str(TRANSCRIPTS / "claim_without_proof.jsonl")
        response = self.stop(transcript_path=path)
        self.assertEqual(response["decision"], "block")
        self.assertIn("show the output as proof", response["reason"])
        self.assertIn("state that no tests exist", response["reason"])
        self.assertIsNone(self.stop(active=True, transcript_path=path))
        gate = json.loads((self.repo.root / ".fablify/state/gate.json").read_text())
        self.assertEqual(gate["consecutive_blocks"], 1)

        self.assertIsNone(self.stop(transcript_path=path, last_assistant_message="I edited the file."))
        path = str(TRANSCRIPTS / "no_claim.jsonl")
        self.assertEqual(self.stop(
            transcript_path=path, last_assistant_message="All tests pass.",
        )["decision"], "block")
        self.assertEqual(self.runs(), 0)

    def test_proof_unavailable_transcripts_and_configured_command(self):
        self.repo.configure()
        fixture = TRANSCRIPTS / "claim_with_proof.jsonl"
        self.assertIsNone(self.stop(transcript_path=str(fixture)))
        for command, decision in (
            ("PYTHONDONTWRITEBYTECODE=1 python -m pytest -q", None),
            ("echo 'x' ';' pytest", "block"),
        ):
            with self.subTest(command=command):
                path = self.repo.write(
                    "command.jsonl",
                    fixture.read_text().replace('"python -m pytest -q"', json.dumps(command)),
                )
                response = self.stop(transcript_path=str(path))
                self.assertEqual(response and response["decision"], decision)
        for contents in (None, b"", b'{"type":\n\xff\n'):
            with self.subTest(contents=contents):
                path = self.repo.root / "transcript.jsonl"
                if contents is not None:
                    path.write_bytes(contents)
                self.assertIsNone(self.stop(
                    transcript_path=str(path), last_assistant_message="All tests pass.",
                ))
        self.assertEqual(self.runs(), 0)

        self.repo.configure("python -m unittest")
        self.assertIsNone(self.stop(transcript_path=str(TRANSCRIPTS / "claim_without_proof.jsonl")))
        self.assertEqual(self.runs(), 1)

    def test_no_git_warns_once_per_session(self):
        sandbox = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(sandbox.cleanup)
        project = Path(sandbox.name)
        (project / ".fablify").mkdir()
        (project / ".fablify/config.json").write_text('{"test_cmd":"python -m unittest"}')
        with patch.dict("os.environ", {"GIT_CEILING_DIRECTORIES": str(ROOT)}):
            warning = {"systemMessage": "Stop gate needs a git repository"}
            self.assertEqual(self.stop(cwd=str(project)), warning)
            self.assertIsNone(self.stop(cwd=str(project)))
            self.assertEqual(self.stop(cwd=str(project), session_id="other"), warning)

    def test_trivial_command_finishes_under_one_second(self):
        self.repo.configure('python -c "pass"')
        # The budget covers the gate's own logic, not interpreter start-up, which
        # can exceed one second on a loaded CI runner.
        start = time.monotonic()
        subprocess.run([sys.executable, "-c", "pass"], check=True)
        baseline = time.monotonic() - start
        start = time.monotonic()
        self.assertIsNone(self.stop())
        self.assertLess(time.monotonic() - start - baseline, 1)
