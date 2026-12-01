import tempfile
import unittest

from scripts.fablify.config import load_config
from scripts.fablify.frontmatter import parse_frontmatter
from scripts.fablify.session_start import CORE_PATH
from tests.helpers.hookrun import ROOT
from tests.test_frontmatter import metadata_paths


class ContextBudgetTests(unittest.TestCase):
    def test_permanent_context_budget(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            config, _ = load_config(directory)
        _, core = parse_frontmatter(CORE_PATH.read_text(encoding="utf-8"))
        total = len(core) + config["lessons"]["max_chars"]

        skills, agents = metadata_paths()
        for path in skills + agents:
            fields, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
            if path in skills and fields.get("disable-model-invocation") is True:
                continue
            total += len(fields["description"])

        self.assertLessEqual(total, 6000, "Permanent context exceeds the 1,500-token estimate")
