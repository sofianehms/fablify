import json
import unittest

from scripts.fablify.symbols import import_findings
from tests.helpers.hookrun import run_in_process
from tests.helpers.toyrepo import ToyRepo


class ImportFindingsTests(unittest.TestCase):
    def setUp(self):
        self.repo = ToyRepo(self)

    def findings(self, text, file="pkg/edit.py"):
        return list(import_findings(file, text, self.repo.root))

    def test_missing_local_symbol(self):
        self.repo.write("pkg/calc.py", """
from math import sqrt as root
import collections.abc
__all__ = ["exported"]
answer, (bonus, rest) = (42, (1, 2))
if True:
    conditional = 1
class Calculator:
    def method(self):
        pass
async def compute():
    nested = 1
""")
        self.assertEqual(self.findings("""
from .calc import answer, bonus, rest, root, collections, exported, conditional, Calculator, compute
from .calc import nope as alias, nested, method
from .calc import *
"""), [(f"pkg/calc.py:{name}", "symbol not found (invented?)")
       for name in ("nope", "nested", "method")])

    def test_js_packages(self):
        self.repo.write("node_modules/@scope/parent/package.json", "{}")
        self.repo.write("pkg/node_modules/near/package.json", "{}")
        self.assertEqual(self.findings("""
import 'leftpadx';
import fs from 'node:fs';
import { strict } from 'assert';
import assert from 'node:assert/strict';
import thing from '@scope/parent/subpath';
const nearby = require('near');
const dynamic = import('@scope/missing/subpath');
// import 'comment'
const example = "require('string')";
""", "pkg/nested/edit.js"), [
            ("leftpadx", "package not found (invented?)"),
            ("@scope/missing", "package not found (invented?)"),
        ])

    def test_python_standard_library(self):
        self.repo.write(".venv/lib/python3.12/site-packages/.keep", "")
        self.assertEqual(self.findings("import json, missing"),
                         [("missing", "Python package not installed?")])

    def test_venv_package_is_present_without_importing_it(self):
        marker = self.repo.root / "imported"
        self.repo.write(".venv/lib/python3.12/site-packages/trap/__init__.py",
                        f"open({str(marker)!r}, 'w').close()\n")
        self.repo.write(".venv/lib/python3.12/site-packages/native.abi3.so", "")
        self.repo.write(".venv/lib/python3.12/site-packages/installed_pkg-1.0.dist-info/METADATA", "")
        self.assertEqual(self.findings("from trap.child import anything\nimport trap, native, installed_pkg"), [])
        self.assertFalse(marker.exists())
        self.assertEqual(self.findings("import missing"), [("missing", "Python package not installed?")])

    def test_python_dependency_fallback(self):
        self.assertEqual(self.findings("import unknown"), [])
        self.repo.write("src/source_pkg/__init__.py", "")
        self.repo.write("pyproject.toml", """
[project]
name = "unrelated"
dependencies = ["some-package>=1", "extra[tools]"]
[project.optional-dependencies]
test = ["test-tool"]
""")
        self.repo.write("requirements-dev.txt", "other-package==1\n# unrelated\n")
        self.assertEqual(self.findings(
            "import source_pkg, some_package, extra, test_tool, other_package, unrelated"
        ), [("unrelated", "Python package not installed?")])

    def test_manifest_without_dependency_declaration_is_ignored(self):
        self.repo.write("pyproject.toml", "[build-system]\nrequires = ['setuptools']\n")
        self.assertEqual(self.findings("import missing"), [])

    def test_python_dependency_fallback_handles_basic_string_quotes(self):
        for specification in (
            '"""requests"""',
            '"""\nrequests\n"""',
            '"""\\\n    requests"""',
            '"""\\ \t\r\n\r\n    reque\\\n    sts"""',
            r'''"""requests; platform_release == 'a\\\" ] # b'"""''',
            r'''"requests; platform_release == 'a\" ] # b'"''',
        ):
            with self.subTest(specification=specification):
                self.repo.write("pyproject.toml",
                                f'[project]\ndependencies = [{specification}, "another-package"]\n')
                self.assertEqual(self.findings("import requests, another_package, missing"),
                                 [("missing", "Python package not installed?")])

    def test_inline_optional_dependencies(self):
        self.repo.write("pyproject.toml", """
[project]
name = "demo"
optional-dependencies = { extra = ["declared-package"] }
""")
        self.assertEqual(self.findings("import declared_package, missing"),
                         [("missing", "Python package not installed?")])

    def test_submodule_imported_from_package(self):
        self.repo.write("pkg/__init__.py", "")
        self.repo.write("pkg/sub.py", "")
        self.repo.write("pkg/nested/__init__.py", "")
        self.assertEqual(self.findings("from . import sub, nested, nope\nfrom pkg import sub"),
                         [("pkg/__init__.py:nope", "symbol not found (invented?)")])

    def test_js_import_with_comment_before_from(self):
        self.assertEqual(
            self.findings("import value /* comment */ from 'missing';", file="pkg/edit.js"),
            [("missing", "package not found (invented?)")],
        )

    def test_plain_import_keeps_local_lookup_when_package_is_missing(self):
        self.repo.write("requirements.txt", "declared-package\n")
        self.repo.write("pkg/sibling.py", "")
        self.assertEqual(self.findings("import declared_package, sibling, missing"), [
            ("missing", "Python package not installed?"),
        ])

    def test_warn_and_ask_deduplicate_import_findings(self):
        self.repo.write("pkg/calc.py", "answer = 42\n")
        for hook, mode in (("post_edit", "warn"), ("pre_edit", "ask")):
            with self.subTest(hook=hook):
                self.repo.write(".fablify/config.json", json.dumps({"read_guard": mode}))
                event = self.event(hook, "from .calc import nope\nfrom .calc import nope")
                output, _ = run_in_process(hook, event)
                self.assertEqual(output.count("pkg/calc.py:nope"), 1)
                self.assertIn("used but not read", output)
                self.assertEqual(run_in_process(hook, event)[0], "")

    def test_hook_logic_under_one_second_for_2000_lines(self):
        self.repo.write("pkg/calc.py", "answer = 42\n")
        source = "\n".join(f"import package{i}" for i in range(1999)) + "\nfrom .calc import nope\n"
        for hook, mode in (("post_edit", "warn"), ("pre_edit", "ask")):
            with self.subTest(hook=hook):
                self.repo.write(".fablify/config.json", json.dumps({"read_guard": mode}))
                output, elapsed = run_in_process(hook, self.event(hook, source))
                self.assertIn("pkg/calc.py:nope", output)
                self.assertLess(elapsed, 1, f"{hook} took {elapsed:.3f}s")

    def event(self, hook, source):
        return {
            "cwd": str(self.repo.root),
            "session_id": hook,
            "tool_name": "Write",
            "tool_input": {"file_path": "pkg/edit.py", "content": source},
        }
