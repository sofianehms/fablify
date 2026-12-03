"""Build disposable Git repositories for hook tests."""

import json
import os
from pathlib import Path
import tempfile

from scripts.fablify import proc

from .hookrun import ROOT


class ToyRepo:
    def __init__(self, testcase, *, parent=ROOT):
        directory = tempfile.TemporaryDirectory(dir=parent)
        testcase.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.git("init", "--quiet", "--template=")
        self.git("config", "user.name", "Fablify Test")
        self.git("config", "user.email", "fablify@example.invalid")

    def git(self, *args):
        result = proc.run(
            ["git", *args], cwd=self.root, timeout_s=5,
            env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
        )
        if result.code:
            raise AssertionError(result.output)
        return result.output.strip()

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def commit(self):
        self.git("add", "--all")
        tree = self.git("write-tree")
        parent = self.git("rev-list", "--all", "--max-count=1")
        parents = ("-p", parent) if parent else ()
        revision = self.git("commit-tree", tree, *parents, "-m", "Record fixture")
        self.git("update-ref", "HEAD", revision)
        return revision

    def configure(self, test_cmd=None, **settings):
        self.write(".fablify/config.json", json.dumps({
            "test_cmd": test_cmd,
            "stop_gate": settings,
        }))
