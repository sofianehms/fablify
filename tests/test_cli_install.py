import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tests.helpers.hookrun import ROOT


class CliInstallTests(unittest.TestCase):
    def test_marketplace_install_and_uninstall(self):
        if os.environ.get("FABLIFY_CLI_TESTS") != "1":
            self.skipTest("Set FABLIFY_CLI_TESTS=1 to run the CLI lifecycle")
        cli = shutil.which("claude")
        if cli is None:
            self.skipTest("claude is absent from PATH")

        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            sandbox = Path(directory).resolve()
            home = sandbox / "home"
            home.mkdir()
            env = {
                "PATH": os.environ["PATH"],
                "HOME": str(home),
                "TMPDIR": str(sandbox),
                "CLAUDE_CONFIG_DIR": str(home / ".claude"),
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            }
            for args in (
                ("marketplace", "add", str(ROOT)),
                ("install", "fablify@fablify"),
                ("uninstall", "fablify@fablify"),
            ):
                with self.subTest(command=args):
                    result = subprocess.run(
                        [cli, "plugin", *args], cwd=sandbox, env=env,
                        text=True, capture_output=True, timeout=30,
                    )
                    if result.stdout.strip():
                        print(result.stdout.strip())
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
