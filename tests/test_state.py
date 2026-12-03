from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.fablify import state
from tests.helpers.hookrun import ROOT


class StateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_atomic_write_and_gitignore(self):
        directory = state.state_dir(self.root)
        path = state.session_dir(self.root, "session_1-ok") / "data.json"
        self.assertEqual(state.read_json(path, {}), {})
        self.assertFalse(directory.exists())
        state.write_json(path, {"version": 1})
        self.assertEqual((directory / ".gitignore").read_text(), "*\n")
        with patch.object(state.os, "replace", side_effect=OSError("test failure")):
            with self.assertRaises(OSError):
                state.write_json(path, {"version": 2})
        self.assertEqual(state.read_json(path), {"version": 1})
        self.assertEqual(list(path.parent.iterdir()), [path])
        state.write_json(path, {"version": 2})
        self.assertEqual(state.read_json(path), {"version": 2})

    def test_invalid_session_identifiers(self):
        for identifier in ("", ".", "../other", "two words", "a\nb", "é"):
            with self.subTest(identifier=identifier):
                with self.assertRaises(ValueError):
                    state.session_dir(self.root, identifier)

    def test_jsonl_rotates_at_size_cap(self):
        path = state.state_dir(self.root) / "log.jsonl"
        with patch.object(state, "LOG_LIMIT", 8):
            state.append_jsonl(path, "a")
            state.append_jsonl(path, "b")
            self.assertEqual(path.read_text(), '"a"\n"b"\n')
            state.append_jsonl(path, "c")
            self.assertEqual(path.read_text(), '"c"\n')
            self.assertEqual(path.with_suffix(".jsonl.1").read_text(), '"a"\n"b"\n')
            with self.assertRaises(ValueError):
                state.append_jsonl(path, "over limit")
        self.assertEqual((path.parent / ".gitignore").read_text(), "*\n")

    def test_writes_refuse_symlinked_ancestors(self):
        target = self.root / "unrelated"
        target.mkdir()
        state_dir = state.state_dir(self.root)
        session = state.session_dir(self.root, "session")
        for parent in (state_dir.parent, state_dir, session.parent, session):
            with self.subTest(parent=parent):
                parent.parent.mkdir(parents=True, exist_ok=True)
                parent.symlink_to(target, target_is_directory=True)
                try:
                    for write in (state.write_json, state.append_jsonl):
                        with self.assertRaises(OSError):
                            write(session / "data", {"version": 1})
                    self.assertEqual(list(target.iterdir()), [])
                finally:
                    parent.unlink()

    def test_writes_refuse_redirected_state_entries(self):
        directory = state.state_dir(self.root)
        directory.mkdir(parents=True)
        target = self.root / "unrelated"
        target.write_text("unchanged")
        path = directory / "data"
        for write, name in (
            (state.write_json, "data"),
            (state.write_json, ".gitignore"),
            (state.append_jsonl, "data"),
            (state.append_jsonl, "data.lock"),
            (state.append_jsonl, "data.1"),
        ):
            with self.subTest(write=write.__name__, name=name):
                entry = directory / name
                entry.unlink(missing_ok=True)
                entry.symlink_to(target)
                try:
                    with self.assertRaises(PermissionError):
                        write(path, {})
                    self.assertTrue(entry.is_symlink())
                    self.assertEqual(target.read_text(), "unchanged")
                finally:
                    entry.unlink()
