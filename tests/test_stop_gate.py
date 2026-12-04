import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts.fablify import stop_gate
from scripts.fablify.journal import journal_path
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
        self.repo.write(".gitignore", "__pycache__/\n.fablify/*\n!.fablify/config.json\n")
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
            env={"PATH": self.path, "TMPDIR": str(self.repo.root / ".fablify")},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout) if result.stdout else None

    def runs(self):
        path = self.repo.root / ".fablify/runs"
        return int(path.read_text()) if path.exists() else 0

    def failures(self):
        return [
            json.loads(line)
            for line in journal_path(self.repo.root).read_text(encoding="utf-8").splitlines()
        ]

    def set_up_replay(self, profile="balanced", enabled=True):
        self.repo.write(".fablify/config.json", json.dumps({
            "profile": profile,
            "test_cmd": "python -m unittest",
            "can_fail": {"enabled": enabled},
        }))

    def write_suspicious_change(self):
        self.repo.write("feature.py", "def feature():\n    return True\n")
        self.repo.write("test_feature.py", """\
import unittest


class FeatureTests(unittest.TestCase):
    def test_feature(self):
        pass
""")

    def test_stop_rejects_symlinked_gate_snapshot_before_running_tests(self):
        other = ToyRepo(self)
        snapshot = '{"consecutive_blocks": 2}'
        target = other.write("gate.json", snapshot)
        path = self.repo.root / ".fablify/state/gate.json"
        path.parent.mkdir(parents=True)
        path.symlink_to(target)

        self.assertEqual(self.stop(), {"systemMessage": "Fablify: hook failed."})
        self.assertEqual(self.runs(), 0)
        self.assertTrue(path.is_symlink())
        self.assertEqual(target.read_text(), snapshot)

    def test_balanced_blocks_suspicious_test_once_then_warns(self):
        self.set_up_replay()
        self.write_suspicious_change()
        response = self.stop()
        self.assertEqual(response["decision"], "block")
        self.assertIn("test_feature.py passes on the previous code", response["reason"])
        self.assertIn("does not test the change", response["reason"])
        self.assertIn("Make it fail first or explain why", response["reason"])
        gate = json.loads((self.repo.root / ".fablify/state/gate.json").read_text())
        self.assertEqual(gate["can_fail_seen"], [["test_feature.py", gate["last_green_fp"]]])
        self.assertEqual(gate["consecutive_blocks"], 1)

        self.assertEqual(self.stop(active=True), {"systemMessage": response["reason"]})
        self.assertEqual(self.runs(), 1)
        records = self.failures()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["kind"], "cannot_fail")
        self.assertEqual(records[0]["detail"], ["test_feature.py"])

    def test_lean_warns_about_suspicious_test_without_blocking(self):
        self.set_up_replay(profile="lean")
        self.write_suspicious_change()
        response = self.stop()
        self.assertEqual(set(response), {"systemMessage"})
        self.assertIn("test_feature.py passes on the previous code", response["systemMessage"])
        self.assertEqual(self.stop(), response)
        self.assertEqual(self.runs(), 1)

    def test_red_verification_does_not_run_can_fail(self):
        self.set_up_replay()
        self.write_suspicious_change()
        self.repo.write("mode.txt", "red")
        with patch.dict(os.environ, {"PATH": self.path}), patch.object(
            stop_gate.can_fail, "analyze",
        ) as analyze:
            response = stop_gate.handle(self.event)
        analyze.assert_not_called()
        self.assertEqual(response["decision"], "block")
        self.assertIn("exited with code 1", response["reason"])

    def test_disabled_can_fail_does_not_run_after_green(self):
        self.set_up_replay(enabled=False)
        self.write_suspicious_change()
        with patch.dict(os.environ, {"PATH": self.path}), patch.object(
            stop_gate.can_fail, "analyze",
        ) as analyze:
            self.assertIsNone(stop_gate.handle(self.event))
        analyze.assert_not_called()
        self.assertEqual(self.runs(), 1)

    def test_committed_change_replays_against_last_green_head(self):
        self.set_up_replay()
        self.assertIsNone(self.stop())
        (self.repo.root / ".fablify/config.json").unlink()
        self.write_suspicious_change()
        self.repo.commit()
        self.repo.write("notes.txt", "Follow-up notes.\n")
        committed = self.repo.commit()
        self.assertEqual(self.repo.git("status", "--porcelain"), "")
        self.set_up_replay()
        self.assertEqual(self.repo.git("status", "--porcelain", "--untracked-files=all"),
                         "?? .fablify/config.json")

        response = self.stop()
        self.assertEqual(response["decision"], "block")
        self.assertIn("test_feature.py passes on the previous code", response["reason"])
        gate = json.loads((self.repo.root / ".fablify/state/gate.json").read_text())
        self.assertEqual(gate["last_green_head"], committed)

    def test_unknown_replay_adds_a_warning(self):
        self.set_up_replay()
        self.write_suspicious_change()
        self.repo.write(".fablify/config.json", json.dumps({
            "test_cmd": "python -m unittest",
            "stop_gate": {"timeout_s": 30},
        }))
        self.assertEqual(self.stop(), {
            "systemMessage": "Could not determine whether some changed tests can fail.",
        })
        self.assertEqual(self.runs(), 1)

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
        gate = json.loads((self.repo.root / ".fablify/state/gate.json").read_text())
        self.assertRegex(gate["last_red"], r"^\d{4}-\d{2}-\d{2}T.*\+00:00$")
        records = self.failures()
        self.assertEqual(len(records), 1)
        self.assertRegex(records[0]["date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(set(records[0]), {"date", "kind", "detail"})
        self.assertEqual(records[0]["kind"], "red_gate")
        self.assertEqual(records[0]["detail"], ["mode.txt"])
        self.assertNotIn("output line", journal_path(self.repo.root).read_text(encoding="utf-8"))

    def test_green_skips_unchanged_worktree_and_rechecks_edits(self):
        self.assertIsNone(self.stop())
        self.assertEqual(self.runs(), 1)
        gate = json.loads((self.repo.root / ".fablify/state/gate.json").read_text())
        self.assertEqual(gate["last_green_head"], self.revision)
        self.assertRegex(gate["last_green"], r"^\d{4}-\d{2}-\d{2}T.*\+00:00$")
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

    def test_trivial_command_runs_once_for_unchanged_fingerprint(self):
        self.repo.configure('python -c "pass"')
        with patch.multiple(
            stop_gate.gitutil,
            toplevel=Mock(return_value=self.repo.root),
            head=Mock(return_value=self.revision),
            fingerprint=Mock(return_value="unchanged"),
            is_dirty=Mock(return_value=False),
        ), patch.object(stop_gate.proc, "run", return_value=stop_gate.proc.Result(
            code=0, output="", timed_out=False, duration_s=0,
        )) as run:
            self.assertIsNone(stop_gate.handle(self.event))
            self.assertIsNone(stop_gate.handle(self.event))

        run.assert_called_once_with(["python", "-c", "pass"], cwd=self.repo.root, timeout_s=300)
