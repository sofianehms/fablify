---
name: tdd
description: Demonstrate a failing test, make it pass with a minimal change, and clean up with green tests.
effort: medium
---
# Test-driven development

Run these steps from the project root. If the runner is not on PATH, invoke
`scripts/fablify-run` from the plugin installation by its absolute path.

1. Write a test for the expected behavior before editing production code.
2. Run `fablify-run tdd red`, optionally with the paths to the new or changed
   tests, and show the delimited failure output. Check that the test fails
   because the behavior is missing or incorrect. If it passes, fails for an
   unrelated reason, or cannot run, resolve that before editing production code.
3. Make the smallest production change that satisfies the test.
4. Run `fablify-run tdd green` and show the output. If the configured test
   command fails, fix the implementation and rerun it before cleaning up.
5. Clean up while preserving behavior. Rerun the green check after cleanup and
   show that the tests still pass. If strict mode requests confirmation for a
   cleanup edit after green has cleared the red state, ask before proceeding.
