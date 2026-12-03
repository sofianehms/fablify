---
name: review
description: Review the current change against its acceptance criteria, verify fixes, and arbitrate unresolved findings.
effort: medium
---
# Review

Begin the review only when requested by the user or invoked by
`/fablify:execute` for `before_plan_end`.

Run from the project root. If the runner is not on PATH, invoke
`scripts/fablify-run` from the plugin installation by its absolute path.

Read the active plan marker at `.fablify/state/active-plan.json`, if present.
Use its slug and base commit and read the plan's acceptance criteria and allowed
files. Without an active plan, use `adhoc-<YYYY-MM-DD>` and HEAD as the initial
base, and use any acceptance criteria supplied by the user. For an existing
review, keep the base stored in `.fablify/review/<slug>.json`.

Run `fablify-run review_state next <slug>` and follow the returned action.
Stop and report any command error before proceeding. Keep the same slug
throughout the review.

- **review** or **rereview**. Prepare a fresh `git diff <base>` and run
  `fablify-run scope check`. Include relevant untracked files, which the diff
  omits. Run `fablify-run config show` and read `config.review.model` from
  its JSON output. Launch the Agent tool with `subagent_type: fablify:reviewer`,
  passing the configured value as its `model` argument. Use a fresh context
  with the diff, relevant files, acceptance criteria, and scope output. Omit
  the author's reasoning. For rereview, also supply
  `fablify-run review_state history <slug>` and ask the
  reviewer to verify earlier fixes and regressions. Use `regression_of` to cite
  the earlier finding when a fix fails or introduces a regression. Raise new
  blockers only for criterion violations, security, or data loss. Save the raw
  output to a temporary file and run
  `fablify-run review_state validate <file>`. Pass its successful JSON output
  to `fablify-run review_state record <slug> <validated-json>` as one argument,
  or save it and pass its file path. Remove the temporary files.
- **fix**. Read `fablify-run review_state history <slug>` and fix the latest
  blocking findings within scope. Fix the defect class, including analogous
  paths within scope. Verify the fixes before running
  `fablify-run review_state fixed <slug>`.
- **arbitrate**. Launch the arbiter with the full history from
  `fablify-run review_state history <slug>`, the current diff, acceptance
  criteria, and scope output. Pass its JSON array to
  `fablify-run review_state followups <slug> <json>` as one argument. After
  that succeeds, run `fablify-run review_state arbitrated <slug>`.
- **done**. Report the outcome (approval or arbitration), verification, and
  any remaining findings. Stop.

After completing any action other than **done**, run `next` again.
