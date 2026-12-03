# Changelog

## [Unreleased]

- Edit hooks flag missing local Python symbols and Python or JavaScript/TypeScript packages in read-guard warn and ask modes.

## [0.1.0] - 2026-12-03

### Added

- Project initialization that verifies the selected test command before saving configuration, and status reporting for settings and progress.
- Scope, planning, and execution workflows with acceptance criteria and verifiable steps.
- Test-driven development and verification workflows with test replay and mutation checks.
- Review findings tied to acceptance criteria, a local failure journal, and approved lessons carried into later sessions.
- Lean, balanced, and max profiles for tuning verification and review behavior.
- Plugin launcher with Python 3.9 support and no third-party runtime dependencies.

#### Hooks

| Event | Matcher | Module | Effect |
| --- | --- | --- | --- |
| `SessionStart` | `startup\|resume\|clear\|compact` | `session_start` | Loads discipline guidance and active lessons, plus an active plan summary on resume or compaction. |
| `Stop` | — | `stop_gate` | Runs configured tests before completion and checks for suspect tests when applicable. Without a configured test command, it checks the transcript for success claims without test evidence. |
| `PostToolUse` | `Read\|Edit\|Write\|MultiEdit` | `post_edit` | Records reads, flags unread or missing references introduced by edits, and runs configured lint after an edit. |
| `PreToolUse` | `Edit\|Write\|MultiEdit` | `pre_edit` | Can pause edits for unread references in ask mode or when strict TDD requires a recent failing test. |
