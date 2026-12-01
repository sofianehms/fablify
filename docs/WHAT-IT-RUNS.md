# What this plugin runs

Fablify registers four hooks. Each command uses the plugin launcher, which
checks for Python 3.9 or later and then dispatches to the listed module.
Timeouts are in seconds. A dash in the Matcher column means the hook runs for
every occurrence of the event. Any hook can record failures in
`.fablify/state/errors.log`, with a lock file and a rotated log.

## Session start

| Event | Matcher | Command | Timeout | Reads | Writes | Runs | Can block? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `SessionStart` | `startup\|resume\|clear\|compact` | `"${CLAUDE_PLUGIN_ROOT}/scripts/fablify-run" session_start` | 10 | Project `.fablify/config.json`, profile option, and the bundled discipline skill | Error log on failure | Git to locate the project root | No |

## Stop gate

| Event | Matcher | Command | Timeout | Reads | Writes | Runs | Can block? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `Stop` | — | `"${CLAUDE_PLUGIN_ROOT}/scripts/fablify-run" stop_gate` | 600 | Project configuration, gate state, Git metadata and changed files, or the supplied transcript when no test command is configured | `.fablify/state/gate.json` and its lock, per-session no-Git notice and lock, and disposable replay worktrees when needed | Git, the configured test command, and targeted test replay commands when applicable | Yes, for a failed test command, a replay finding configured to block, or a success claim without test evidence in transcript mode |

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
| `PreToolUse` | `Edit\|Write\|MultiEdit` | `"${CLAUDE_PLUGIN_ROOT}/scripts/fablify-run" pre_edit` | 10 | Project configuration and, in ask mode, event file paths and added text, referenced path existence, and session read and finding state | Session `reads.json.lock` and `flagged.json` under `.fablify/state/sessions/` in ask mode | Git to locate the project root | Can pause an edit for confirmation in ask mode |

## What it never does

The hooks do not make network requests, send telemetry, read `.env` files
through Fablify's file readers, modify user settings, or write to
`${CLAUDE_PLUGIN_DATA}`. Fablify's persistent project state lives under
`.fablify/`. A replay also temporarily updates Git's worktree registrations.
Configured test and lint commands run with the user's permissions and can have
side effects of their own.
