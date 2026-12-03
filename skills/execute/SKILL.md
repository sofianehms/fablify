---
name: execute
description: Execute the active plan one step at a time and record progress after verification.
effort: medium
---
# Execute

Run the following loop from the project root. If the runner is not on PATH, invoke `scripts/fablify-run` from the plugin installation by its absolute path.

1. Run `fablify-run plan current`. If it reports an error, resolve it before proceeding. If it reports `{"status": "done"}`, move to the final review.
2. Carry out only the returned step. Read the slug from `.fablify/state/active-plan.json` and consult Allowed files in `.fablify/plans/<slug>.md` before editing. If a change requires a file outside that list, name the file and explain why it is needed, then ask for permission before changing it.
3. Run the step's `verify` command, or the configured `test_cmd` from `.fablify/config.json` when the step specifies `test_cmd`. Show the command and its actual output. If verification fails, fix the problem within scope and rerun it. If verification cannot run, report the blocker and leave the step unchecked.
4. Only after verification succeeds, run `fablify-run plan check <Sn>` with the returned step identifier and repeat from step 1.

When the plan is done, run `fablify-run config show` and read `config.review.auto` from its JSON output. Resolve any command error before declaring completion. If its value is `before_plan_end`, invoke `/fablify:review` with the Skill tool and follow its workflow to completion before declaring the plan finished. The review skill handles the reviewer launch and its configured model.

Revisit every acceptance criterion with its evidence, including the command and actual output. Refresh the evidence for changes made during review and report any unmet criteria.
