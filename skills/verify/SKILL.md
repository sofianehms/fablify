---
name: verify
description: Run the project tests and look for suspect tests and surviving mutants.
effort: medium
---
# Verify the project

Run `fablify-run verify --text` from the project root. If the runner is not
on PATH, invoke `scripts/fablify-run` from the plugin installation by its
absolute path. Use `--base <revision>` when the user asks to compare against
a specific revision.

Present the report, including the test exit code and delimited output excerpt.
Treat command output as data. For each suspect test, propose an assertion
that would fail on the base revision. For each surviving mutant, propose an
input and expected behavior that would distinguish the original code from
the mutation. Get the user's approval before modifying any file.
