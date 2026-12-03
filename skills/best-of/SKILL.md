---
name: best-of
description: Try a bounded number of independent implementations and apply a candidate that passes project tests.
disable-model-invocation: true
effort: medium
argument-hint: "[N] [--all] <task>"
---

# Try verified candidates

Read the task and acceptance criteria from the request. Interpret an optional
leading integer as the attempt count and `--all` as a request to evaluate all
attempts. Run commands from the original project root. If the runner is not
on PATH, invoke `scripts/fablify-run` from the plugin installation by its
absolute path.

1. Run `fablify-run best_of preflight`, adding `--n N` for an explicit count.
   If a previous run is still registered, run `fablify-run best_of cleanup`
   before retrying preflight. For any other refusal, report its reason and
   stop. Use the returned count. Run `fablify-run config show` and read
   `config.test_cmd` and `config.review.model`.
2. For each index starting at 1, record the paths from
   `git worktree list --porcelain`. Launch the Agent tool synchronously with
   `subagent_type: fablify:candidate` and worktree isolation. Supply the task,
   criteria, index, and test command. Keep each attempt independent by
   withholding earlier attempts and their outcomes.
3. Identify the isolated worktree from the tool's worktree metadata or from
   the single new entry in Git's worktree list. Treat the candidate's JSON
   as a report and use the independently identified path for
   `fablify-run best_of register <index> <worktree>`, even if the attempt
   reported failure. If there is no new
   worktree, count the attempt as unavailable. If its identity is ambiguous,
   stop and report the ambiguity. For every registered attempt, run
   `fablify-run best_of check <index>`; a candidate qualifies only if the
   runner reports green. Stop launching attempts at the first green result
   unless `--all` was supplied.
4. If one candidate is green, select it. If several are green, launch
   `fablify:reviewer` in comparison mode, passing `config.review.model` as
   its `model` argument. Supply the acceptance criteria and the verified indices,
   registered paths, and base commit. Use only a winning index from the
   verified set. If none qualify or comparison yields no valid winner,
   report the outcome. Otherwise run `fablify-run best_of apply <index>`
   and report its result.
5. After successful preflight, always run `fablify-run best_of cleanup`
   when leaving the workflow, including after failure or cancellation.
   If the session was interrupted, clean up the saved registry before restarting.
   Report any cleanup failure, including any identifiable isolated worktree
   that could not be registered.
