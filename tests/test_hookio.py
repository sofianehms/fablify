import fcntl
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.fablify import hookio
from tests.helpers.hookrun import ROOT, run_in_process, run_launcher


PROBE = """\
from .hookio import run_hook

def handler(event):
    if event.get("connect"):
        from socket import create_connection
        create_connection(("127.0.0.1", 1))
    raise RuntimeError(event.get("private"))

def main(argv):
    return run_hook("probe", handler)
"""


class HookTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_handler_output_and_timing(self):
        module = SimpleNamespace(main=lambda argv: hookio.run_hook("sample", lambda event: event))
        event = json.loads((ROOT / "tests/fixtures/hooks/stop.json").read_text())
        output, duration = run_in_process(module, event)
        self.assertEqual(json.loads(output), event)
        self.assertLess(duration, 1)

    def test_no_response(self):
        module = SimpleNamespace(main=lambda argv: hookio.run_hook("sample", lambda event: None))
        output, _ = run_in_process(module, {})
        self.assertEqual(output, "")

    def test_debug_reraises(self):
        module = SimpleNamespace(main=lambda argv: hookio.run_hook("sample", lambda event: 1 / 0))
        with patch.dict(os.environ, {"FABLIFY_DEBUG": "1"}):
            with self.assertRaises(ZeroDivisionError):
                run_in_process(module, {})

    def test_oversized_and_invalid_events(self):
        for payload, limit in ((b"{}", 1), (b"{", 10), (b"[]", 10)):
            with self.subTest(payload=payload):
                stdin = SimpleNamespace(buffer=io.BytesIO(payload))
                with patch("sys.stdin", stdin), patch.object(hookio, "EVENT_LIMIT", limit):
                    with patch.object(hookio, "fail_open", return_value=0) as fail:
                        hookio.run_hook("sample", self.fail)
                self.assertIsInstance(fail.call_args.args[1], ValueError)

    def prepare_launcher(self):
        shutil.copytree(ROOT / "scripts", self.root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        (self.root / "scripts/fablify/probe.py").write_text(PROBE, encoding="utf-8")

    def test_launcher_logs_error_without_event_content(self):
        self.prepare_launcher()
        result = run_launcher("probe", {"cwd": str(self.root), "private": "sample private text"},
                              root=self.root, env={"GIT_CEILING_DIRECTORIES": str(ROOT)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("systemMessage", json.loads(result.stdout))
        log = (self.root / ".fablify/state/errors.log").read_text()
        self.assertNotIn("sample private text", log)
        self.assertNotIn("private", log)
        self.assertNotIn(str(self.root), log)
        entry = json.loads(log)
        self.assertEqual(entry["hook"], "probe")
        self.assertEqual(entry["type"], "RuntimeError")
        self.assertEqual(entry["file"], "fablify/probe.py")
        self.assertGreater(entry["line"], 0)
        self.assertTrue(entry["date"])

    def test_launcher_blocks_network(self):
        self.prepare_launcher()
        result = run_launcher("probe", {"cwd": str(self.root), "connect": True}, root=self.root, env={"GIT_CEILING_DIRECTORIES": str(ROOT)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("systemMessage", json.loads(result.stdout))
        entry = json.loads((self.root / ".fablify/state/errors.log").read_text())
        self.assertEqual(entry["type"], "NetworkBlockedError")

    def test_launcher_rejects_invalid_module(self):
        self.prepare_launcher()
        result = run_launcher("probe.extra", {}, root=self.root, env={"GIT_CEILING_DIRECTORIES": str(ROOT)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("systemMessage", json.loads(result.stdout))
        entry = json.loads((self.root / ".fablify/state/errors.log").read_text())
        self.assertEqual(entry["type"], "ValueError")
        self.assertEqual(entry["hook"], "launcher")

    def test_launcher_skips_logging_when_lock_is_busy(self):
        self.prepare_launcher()
        directory = self.root / ".fablify/state"
        directory.mkdir(parents=True)
        log = directory / "errors.log"
        env = {"GIT_CEILING_DIRECTORIES": str(ROOT)}
        with (directory / "errors.log.lock").open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            start = monotonic()
            result = run_launcher("probe", {"cwd": str(self.root)}, root=self.root, env=env)
            self.assertLess(monotonic() - start, 1)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), {"systemMessage": "Fablify: hook failed."})
            self.assertFalse(log.exists())

        result = run_launcher("probe", {"cwd": str(self.root)}, root=self.root, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(log.read_text())["type"], "RuntimeError")

    def test_launcher_refuses_redirected_error_log(self):
        self.prepare_launcher()
        directory = self.root / ".fablify/state"
        directory.mkdir(parents=True)
        target = self.root / "unrelated"
        target.write_text("unchanged")
        (directory / "errors.log").symlink_to(target)
        result = run_launcher("probe", {"cwd": str(self.root)}, root=self.root,
                              env={"GIT_CEILING_DIRECTORIES": str(ROOT)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"systemMessage": "Fablify: hook failed."})
        self.assertEqual(target.read_text(), "unchanged")

    def test_launcher_without_python(self):
        result = run_launcher("probe", {}, env={"PATH": str(self.root)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "systemMessage": "Fablify: Python 3.9+ not found; hooks are disabled.",
        })
