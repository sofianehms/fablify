import json
import shlex
import sys
import unittest

from tests.helpers.hookrun import ROOT, run_in_process, run_launcher
from tests.helpers.toyrepo import ToyRepo


FIXTURES = ROOT / "tests" / "fixtures" / "hooks"


class EditHookTests(unittest.TestCase):
    def setUp(self):
        self.repo = ToyRepo(self)

    def event(self, fixture, file="pkg/edit.py", **tool_input):
        event = json.loads((FIXTURES / f"{fixture}.json").read_text(encoding="utf-8"))
        event["cwd"] = str(self.repo.root)
        event["tool_input"].update(file_path=str(self.repo.root / file), **tool_input)
        return event

    def context(self, event):
        output, _ = run_in_process("post_edit", event)
        if not output:
            return ""
        response = json.loads(output)["hookSpecificOutput"]
        self.assertEqual(response["hookEventName"], "PostToolUse")
        return response["additionalContext"]

    def configure(self, **settings):
        self.repo.write(".fablify/config.json", json.dumps(settings))

    def lint(self, code, replacement=""):
        self.configure(lint_cmd=shlex.join([sys.executable, "-c", code]) + replacement)

    def test_missing_relative_write(self):
        event = self.event("post_write", content="from .helpers import x")
        run = run_launcher("post_edit", event)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertIn("pkg/helpers.py: not found (invented?)",
                      json.loads(run.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_unread_then_read_and_session_isolation(self):
        self.repo.write("pkg/helpers.py", "x = 1\n")
        event = self.event("post_edit", new_string="from .helpers import x")
        self.assertIn("pkg/helpers.py: used but not read in this session", self.context(event))
        self.assertEqual(self.context(event), "")

        event["session_id"] = "other-session"
        read = self.event("post_read", "pkg/helpers.py")
        read["session_id"] = event["session_id"]
        self.assertEqual(self.context(read), "")
        # This pair has never been flagged in the second session.
        self.assertEqual(self.context(event), "")
        event["session_id"] = "third-session"
        self.assertIn("not read", self.context(event))

    def test_external_imports(self):
        self.assertEqual(self.context(self.event("post_write", content="import os\nimport requests")), "")

    def test_typescript_index_and_writes_count_as_reads(self):
        self.repo.write("web/util/index.ts", "")
        event = self.event("post_edit", "web/edit.ts", new_string="import {x} from './util'")
        self.assertIn("web/util/index.ts: used but not read", self.context(event))
        self.assertEqual(self.context(self.event("post_write", "web/util/index.ts", content="")), "")
        event["tool_input"]["file_path"] = "web/another.ts"
        self.assertEqual(self.context(event), "")

    def test_ask_form_and_post_lint(self):
        self.repo.write("pkg/helpers.py", "x = 1\n")
        self.lint("import sys; print(sys.argv[1] + ': lint issue'); sys.exit(1)")
        settings = self.repo.root / ".fablify/config.json"
        self.configure(**json.loads(settings.read_text()), read_guard="ask")
        event = self.event("pre_edit", new_string="from .helpers import x")
        run = run_launcher("pre_edit", event)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertEqual(json.loads(run.stdout), {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": "pkg/helpers.py: used but not read in this session",
        }})
        self.assertEqual(run_in_process("pre_edit", event)[0], "")
        post = self.event("post_edit", new_string="from .helpers import x\nfrom .missing import y")
        context = self.context(post)
        self.assertIn("pkg/edit.py: lint issue", context)
        self.assertNotIn("not found", context)
        self.configure(read_guard="off")
        self.assertEqual(run_in_process("pre_edit", event)[0], "")
        self.assertEqual(self.context(post), "")

    def test_lint_filters_and_bounds_output(self):
        self.lint(
            "import pathlib, sys; assert pathlib.Path('pkg').is_dir(); "
            "assert sys.argv[1:] == ['--file=pkg/edit space.py', '--last']; "
            "file = sys.argv[1].split('=', 1)[1]; "
            "[print(f'{file}: {i}') for i in range(35)]; "
            "print(f'other/{file}: unrelated'); print('other.py: unrelated'); sys.exit(1)",
            " '--file={file}' --last",
        )
        self.repo.write("pkg/edit space.py", "")
        event = self.event("post_edit", "pkg/edit space.py")
        opening, output = self.context(event).split("<<<FABLIFY_OUTPUT lint\n")
        self.assertTrue(opening.strip())
        self.assertEqual(output.splitlines(), [
            *(f"pkg/edit space.py: {i}" for i in range(5, 35)), "FABLIFY_OUTPUT>>>",
        ])

        self.lint("import sys; print(sys.argv[1] + ': ' + 'x' * 3000); sys.exit(1)")
        output = self.context(event).split("<<<FABLIFY_OUTPUT lint\n")[1]
        self.assertEqual(output, "x" * 2000 + "\nFABLIFY_OUTPUT>>>")

    def test_absent_and_succeeding_lint(self):
        event = self.event("post_edit")
        self.assertEqual(self.context(event), "")
        self.lint("import sys; print(sys.argv[1] + ': successful')")
        self.assertEqual(self.context(event), "")

    def test_lint_timeout(self):
        self.lint("import time; time.sleep(60); open('lint-finished', 'w').close()")
        output, elapsed = run_in_process("post_edit", self.event("post_edit"))
        self.assertGreaterEqual(elapsed, 20)
        self.assertLess(elapsed, 25)
        self.assertEqual(json.loads(output), {"hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": "Lint command timed out after 20 s.",
        }})
        self.assertFalse((self.repo.root / "lint-finished").exists())

    def test_multiedit_cap_and_sensitive_paths(self):
        event = self.event("post_edit", "docs/edit.md")
        event["tool_name"] = "MultiEdit"
        event["tool_input"]["old_string"] = "[old](old.md)"
        event["tool_input"]["edits"] = [
            {"new_string": "[private](.env)\n" + "\n".join(f"[ref]({i}.md)" for i in range(9))},
            {"new_string": "[ten](9.md)\n[eleven](10.md)"},
        ]
        self.assertEqual(self.context(event).splitlines(),
                         [f"docs/{i}.md: not found (invented?)" for i in range(10)])
        self.assertEqual(self.context(event), "docs/10.md: not found (invented?)")
        self.assertEqual(self.context(self.event("post_read", "docs/.env")), "")
        self.assertEqual(self.context(self.event("post_write", "docs/.env", content="ignored")), "")

    def test_hook_logic_under_one_second_for_2000_lines(self):
        source = "\n".join(f"from .helper{i} import x" for i in range(2000))
        for module, fixture, mode in (
            ("post_edit", "post_edit", "warn"),
            ("pre_edit", "pre_edit", "ask"),
        ):
            with self.subTest(module=module):
                self.configure(read_guard=mode)
                event = self.event(fixture, new_string=source)
                event["session_id"] = module
                output, elapsed = run_in_process(module, event)
                self.assertIn("not found", output)
                self.assertLess(elapsed, 1, f"{module} took {elapsed:.3f}s")
