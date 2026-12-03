---
name: execute
description: Execute the active plan one step at a time and record progress after verification.
effort: medium
---
# Execute

Run the following loop from the project root. If the runner is not on PATH, invoke `scripts/fablify-run` from the plugin installation by its absolute path.

Run `fablify-run config show` and read `config.execute.subagent` from its JSON output. Resolve any command error before proceeding. Delegate steps when the value is `true` or the user requests it. The default `false` keeps execution in the main context.

1. Run `fablify-run plan current`. If it reports an error, resolve it before proceeding. If it reports `{"status": "done"}`, move to the final review.
2. Carry out only the returned step. Read the slug from `.fablify/state/active-plan.json` and consult Allowed files in `.fablify/plans/<slug>.md` before editing. If a change requires a file outside that list, name the file and explain why it is needed, then ask for permission before changing it.
   - Resolve the verification command from the step's `verify` field, using the effective `config.test_cmd` when the field specifies `test_cmd`.
   - When delegating, launch a fresh Agent with `subagent_type: fablify:implementer`. Pass only the current step with its resolved verification command, the acceptance criteria, Allowed files, and a short summary of the plan goal. Wait for its result before continuing.
   - Check that the result is a JSON object with the reported step, status, verification command and exit code, changed-file list, and notes. Confirm it matches the current step and resolved command, reports `done` with exit code zero, and lists only allowed files. If the result is invalid or reports a failure, resolve the problem within scope before proceeding. If it cannot be resolved, report the blocker and leave the step unchecked.
3. Run the resolved verification command in the main context, even when the implementer reports success. Show the command and its actual output. If verification fails, fix the problem within scope and rerun it in the main context. If verification cannot run, report the blocker and leave the step unchecked.
4. Only after verification succeeds, run `fablify-run plan check <Sn>` with the returned step identifier and repeat from step 1.

When the plan is done, run `fablify-run config show` and read `config.review.auto` from its JSON output. Resolve any command error before declaring completion. If its value is `before_plan_end`, invoke `/fablify:review` with the Skill tool and follow its workflow to completion before declaring the plan finished. The review skill handles the reviewer launch and its configured model.

Revisit every acceptance criterion with its evidence, including the command and actual output. Refresh the evidence for changes made during review and report any unmet criteria.
