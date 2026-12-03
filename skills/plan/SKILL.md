---
name: plan
description: Turn an agreed scope into a written plan with verifiable criteria and short steps.
effort: high
disable-model-invocation: true
---
# Plan

1. Start from the confirmed brainstorm summary. Resolve any remaining ambiguity with the user before writing.
2. Use the bundled [plan template](plan-template.md) to write `.fablify/plans/<slug>.md` in English. Use lowercase letters, digits, and hyphens for the slug. Make each acceptance criterion observable and list exclusions explicitly. List one project-relative glob per line under Allowed files. Include the intended paths, using `*` within a path component and `**` across directories.
3. Order the work into steps of 2 to 15 minutes. Give each step a unique identifier and an executable verification command. Use `(verify: test_cmd)` only when the project defines `test_cmd` in `.fablify/config.json`.
4. From the project root, run `fablify-run plan validate <file>` and fix any reported errors. After validation succeeds, run `fablify-run plan activate <slug>`. If the runner is not on PATH, invoke `scripts/fablify-run` from the plugin installation by its absolute path.
5. Show the written plan to the user and report whether it was activated.
