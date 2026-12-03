# What this plugin runs

Fablify registers four hooks. Each command uses the plugin launcher, which
checks for Python 3.9 or later and then dispatches to the listed module.
Timeouts are in seconds. A dash in the Matcher column means the hook runs for
every occurrence of the event. Any hook can record failures in
`.fablify/state/errors.log`, with a lock file and a rotated log.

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

The local journal records red test blocks, new suspect tests, surviving mutants,
and flagged out-of-scope paths. Surviving mutants trigger a user warning without
blocking the turn. Each entry contains a UTC date, an event kind, and path or
test identifiers. Use `scripts/fablify-run lessons failures --since YYYY-MM-DD`
to count events from that date onward, or `scripts/fablify-run lessons list`
to inspect the project lessons.

On nonblocking turns, the hook warns about up to ten changed files outside
the active plan and configured allowances. It records each warned file set in
`.fablify/state/gate.json` and reports any additional file count.

Without a Git repository, the gate runs no test or replay command. When no
test command is configured, it can still check the supplied transcript for
evidence. Replay creates a temporary checkout and removes it and its Git
worktree registration after use.

## Post-tool tracking and edit checks

| Event | Matcher | Command | Timeout | Reads | Writes | Runs | Can block? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `PostToolUse` | `Read\|Edit\|Write\|MultiEdit` | `"${CLAUDE_PLUGIN_ROOT}/scripts/fablify-run" post_edit` | 30 | Event file paths and added text, referenced path existence, session read and finding state, and project configuration for edits | Session `reads.json`, its lock, and `flagged.json` under `.fablify/state/sessions/` | Git to locate the project root and the configured lint command after an edit | No |

## Pre-edit confirmation

| Event | Matcher | Command | Timeout | Reads | Writes | Runs | Can block? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `PreToolUse` | `Edit\|Write\|MultiEdit` | `"${CLAUDE_PLUGIN_ROOT}/scripts/fablify-run" pre_edit` | 10 | Project configuration, project `.fablify/state/tdd.json` for non-test edits in strict TDD mode, and, in ask mode, event file paths and added text, referenced path existence, and session read and finding state | Session `reads.json.lock` and `flagged.json` under `.fablify/state/sessions/` in ask mode | Git to locate the project root | Can pause an edit for read-before confirmation in ask mode or when strict TDD mode has no recent failing test |

## What it never does

The hooks do not make network requests, send telemetry, read `.env` files
through Fablify's file readers, modify user settings, or write to
`${CLAUDE_PLUGIN_DATA}`. Fablify's persistent project state lives under
`.fablify/`. A replay also temporarily updates Git's worktree registrations.
Configured test and lint commands run with the user's permissions and can have
side effects of their own.
