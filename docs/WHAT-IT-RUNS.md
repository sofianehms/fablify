# What this plugin runs

Fablify registers four hooks. Each command uses the plugin launcher, which
checks for Python 3.9 or later and then dispatches to the listed module.
Timeouts are in seconds. A dash in the Matcher column means the hook runs for
every occurrence of the event. Hooks read a JSON event from standard input
and return any response as JSON on standard output. Any hook can record failures in
`.fablify/state/errors.log`, with a lock file and a rotated log.
Handled hook errors return a nonblocking warning by default.

## Session start

| Event | Matcher | Command | Timeout | Reads | Writes | Runs | Can block? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `SessionStart` | `startup\|resume\|clear\|compact` | `"${CLAUDE_PLUGIN_ROOT}/scripts/fablify-run" session_start` | 10 | Project `.fablify/config.json`, profile option, the bundled discipline skill, `.fablify/lessons.md`, and active plan state and Markdown on resume or compaction | Error log on failure | Git to locate the project root | No |

Every session start includes complete active lessons, newest first, within
`lessons.max_chars` including the heading. On resume or compaction, the hook
appends an active plan summary of up to
1,200 characters including its heading. This summary is outside the permanent
context budget. Missing plan files and invalid plans are logged.

## Stop gate

| Event | Matcher | Command | Timeout | Reads | Writes | Runs | Can block? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `Stop` | — | `"${CLAUDE_PLUGIN_ROOT}/scripts/fablify-run" stop_gate` | 600 | Project configuration, gate state, Git metadata, changed files, active plan state and allowed paths, and the supplied transcript when no test command is configured | `.fablify/state/gate.json` and its lock, `.fablify/state/failures.jsonl` and its lock, per-session no-Git notice and lock, and disposable replay and mutation worktrees when needed | Git, the configured test command, targeted test replay when applicable, and mutation in the max profile with at least 30 seconds remaining | Yes, for a failed test command, a replay finding configured to block, or a success claim without test evidence in transcript mode |

With a configured test command, the gate reuses a green result for the same
worktree fingerprint. A missing command or timeout produces a warning.
Repeated failures on unchanged files during the same stop cycle and exhaustion
of the block limit also produce warnings. With no test command configured,
the gate inspects the last 2 MiB of the supplied transcript for test claims and
recognized test invocations.

The local journal records red test blocks, new suspect tests, surviving mutants,
and flagged out-of-scope paths. Surviving mutants trigger a user warning without
blocking the turn. Each entry contains a UTC date, an event kind, and path or
test identifiers.

On nonblocking turns, the hook warns about up to ten changed files outside
the active plan and configured allowances. It records each warned file set in
`.fablify/state/gate.json` and reports any additional file count.

Replay copies changed tests into a temporary checkout of the base revision.
Mutation testing changes source in a disposable checkout. Both remove their
temporary checkouts and Git worktree registrations on cleanup.

## Post-tool tracking and edit checks

| Event | Matcher | Command | Timeout | Reads | Writes | Runs | Can block? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `PostToolUse` | `Read\|Edit\|Write\|MultiEdit` | `"${CLAUDE_PLUGIN_ROOT}/scripts/fablify-run" post_edit` | 30 | Event file paths and added text, referenced path existence, static import checks, session read and finding state, and project configuration for edits | Session `reads.json`, its lock, and `flagged.json` under `.fablify/state/sessions/` | Git to locate the project root and the configured lint command after an edit | No |

## Pre-edit confirmation

| Event | Matcher | Command | Timeout | Reads | Writes | Runs | Can block? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `PreToolUse` | `Edit\|Write\|MultiEdit` | `"${CLAUDE_PLUGIN_ROOT}/scripts/fablify-run" pre_edit` | 10 | Project configuration, project `.fablify/state/tdd.json` for non-test edits in strict TDD mode, and, in ask mode, event file paths and added text, referenced path existence, static import checks, and session read and finding state | Session `reads.json.lock` and `flagged.json` under `.fablify/state/sessions/` in ask mode | Git to locate the project root | Can pause an edit for read-before confirmation in ask mode or when strict TDD mode has no recent failing test |

Both edit hooks check added imports when the read guard is active. They read
local Python module source to check declared names and inspect project paths
and dependency manifests to check package names. Python package checks use
the standard library, the project root and `src/`, and site-packages in
`.venv/` or `venv/`. Without either environment, the hooks warn about unknown
Python packages only when the project has a readable `pyproject.toml` or
`requirements*.txt`. JavaScript and TypeScript checks use Node built-ins and
look for the package under `node_modules/` from the edited file up to the
project root.

The checks parse Python source and inspect filesystem entries without executing
imported code. Findings share the read guard's ten-finding limit and session
deduplication. Symbols inside third-party Python packages and package versions
are outside the scope of these checks.

## Profiles

The project setting in `.fablify/config.json` takes precedence over the plugin
profile option. The default is `balanced`. Individual project settings can
override profile defaults.

- **Lean (`lean`).** Warns on read-before findings and suspicious tests found
  by replay. Mutation testing and best-of are disabled. Review is on demand.
- **Balanced (`balanced`).** Keeps read-before warnings and blocks the first
  suspicious replay finding for a given test and worktree fingerprint. A
  second failure in the same stop cycle suggests running `/fablify:review`.
  Mutation testing is available through `/fablify:verify` and is off in the
  Stop hook. Best-of defaults to two candidates.
- **Max (`max`).** Keeps the first replay block and asks for confirmation
  before edits with read-before findings. The execute workflow requests review
  before plan completion. The Stop hook can run mutation testing after a green
  test run when at least 30 seconds remain. Best-of defaults to three candidates.

Strict TDD is off by default in all profiles. Hooks never launch a reviewer
directly. Best-of runs only on request.

## Best-of

The workflow creates isolated Git worktrees sequentially. Each attempt runs
the configured project tests in its own worktree. The runner reruns those
tests independently with the configured Stop gate timeout. Only a passing
patch can be applied, and the original worktree must still match its
starting state. Application includes non-ignored untracked files and stages
the winning patch.

Cleanup force-removes the registered worktrees and prunes stale Git
registrations. The registry remains available after interruption so cleanup
can resume. An interruption before registration can leave an isolated
worktree that requires manual removal.

## Data written

Fablify creates project files as needed, at the worktree root or in the current
directory when Git cannot resolve a root.

```text
.fablify/
  config.json          Project options, initialized by the init workflow
  lessons.md           Saved lessons eligible for session context
  plans/               Plan Markdown and progress checklists
  review/              Per-plan review records and findings
  followups.md         Deferred review findings
  state/
    .gitignore         Ignores generated state
    active-plan.json   Active plan and its base revision
    best-of.json       Active best-of run and candidate worktree registry
    gate.json          Test fingerprints, block counts, and warning history
    tdd.json           Timestamp of the most recent recorded failing test
    failures.jsonl     Local test, replay, mutation, and scope journal
    errors.log         Hook failure metadata and source locations
    sessions/          Read paths, flagged references, and no-Git notices
```

State files can have adjacent lock files. The error log can also have a
rotated copy. Replay and mutation use the system temporary
directory and update Git worktree metadata during the run.

## Uninstall

Uninstall the plugin through the host's plugin manager. To remove the project's
Fablify data, remove `.fablify/` manually from each project where it was used.
Save any plans or lessons you want to keep first. Fablify writes nothing to
`${CLAUDE_PLUGIN_DATA}`, so there is no plugin data directory cleanup to do.

## What it never does

The hooks do not make network requests, send telemetry, modify user settings, or write to
`${CLAUDE_PLUGIN_DATA}`. Fablify's persistent project state lives under
`.fablify/`. A replay also temporarily updates Git's worktree registrations.
Configured test and lint commands run with the user's permissions and can have
side effects of their own.

## Known limits

- The Git-backed Stop gate is inactive outside a Git repository. With a
  configured test command it emits a warning and skips verification. With no
  test command configured, the enabled gate can still check the supplied
  transcript for a success claim without test evidence.
- The reviewer has Bash access. Its instructions limit Bash to tests that leave
  the worktree unchanged, and the agent definition has no enforced Bash command
  pattern allowlist.
- The edit hooks cover the listed tools. Changes made through Bash or another
  unlisted tool bypass the edit hooks. Replay and mutation worktrees isolate
  checkout changes, while subprocesses still have the user's permissions.
