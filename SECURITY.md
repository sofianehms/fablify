# Security

Review the [hook inventory and known limits](docs/WHAT-IT-RUNS.md) before
installing Fablify. Pin the marketplace to a full commit SHA from
`sofianehms/fablify` that you have reviewed. Review the changes before updating
the pin. Use the plugin in projects whose configuration, tests, and lint
commands you trust.

| Threat | Mitigations and limits |
| --- | --- |
| Spoofing | Verify the marketplace owner and repository, then pin the reviewed commit SHA to avoid changes through moving branches or tags. |
| Tampering | Tests compare the hook inventory with the registered events, matchers, commands, and timeouts. Review the manifest and launcher at the pinned revision. Project state uses atomic JSON writes and locks where writers coordinate. Project file readers and state writers reject symlinks on protected paths. Anyone with write access to the project can still change its configuration or state. |
| Information leakage | Fablify's file readers screen sensitive paths. Hook failure logs record metadata without the event payload or exception message. The hooks send no telemetry. Test and lint output, lesson text, and plan summaries can enter session context, so keep sensitive material out of them. |
| Denial of service | Hook input is capped at 10 MiB. Hook timeouts, command deadlines, bounded test and lint output, log rotation, and the Stop gate's block limit (three by default) constrain resource use. Handled hook errors allow the session to continue. |
| Privilege escalation | Configured test and lint commands are invoked as argument lists without an implicit shell. Replay and mutation use disposable worktrees. Child processes retain the user's permissions, and the reviewer's Bash instructions are advisory. Review executable project configuration before use. |
| Prompt injection | Test and lint excerpts are marked as data and escape embedded output delimiters. The reviewer excludes file-editing tools and returns structured findings that the review workflow validates. Session context can still include project-controlled lessons and plan text. Review these files before enabling the plugin in an unfamiliar project. |

## Report a vulnerability

Use the [repository's GitHub Security Advisories](https://github.com/sofianehms/fablify/security/advisories)
and select **Report a vulnerability** to submit a private report. Include the
affected commit or version, steps to reproduce, and the impact. Redact sensitive
values from any attached logs or examples.
