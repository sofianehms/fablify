# ⚡ Fablify

![Release](https://img.shields.io/badge/Release-0.1.0-blueviolet)
![Language](https://img.shields.io/badge/Language-Python-1d50de)
![Dependencies](https://img.shields.io/badge/Dependencies-none-2ea44f)
![CI](https://img.shields.io/badge/CI-GitHub%20Actions-fa8925)


## ***Bring Opus closer to Fable.***

Fablify is a Claude Code plugin that brings some of Fable's working habits to Opus: **plan before editing, prove the change with tests, get an independent review, and remember past failures.** The goal: fewer "done" claims without evidence.

> **Try asking** · "/fablify:debug the crash when the config file is empty." Fablify reproduces it, tests a hypothesis, fixes the root cause and keeps a regression test.
>
> *Example for a project with a configured test command.*

[**Install Fablify ↓**](#️-install) · [See the commands](#-run) · [Benchmark (coming soon)](#-benchmark)

It can catch some workflow and test failures, but it cannot fix incorrect
requirements, make weak tests comprehensive, or guarantee a correct or
secure change.

<br/>

## 📋 Summary

* **[📋 Summary](#-summary)**
* **[💡 Why Fablify](#-why-fablify)**
* **[✨ Features](#-features)**
* **[🛠️ Install](#️-install)**
* **[🚀 Run](#-run)**
* **[📊 Benchmark](#-benchmark)**
* **[🧪 Develop](#-develop)**
* **[🤝 Contribute](#-contribute)**
* **[🔒 Security](#-security)**
* **[🙏 Credits](#-credits)**
* **[📄 License](#-license)**

<br/>

## 💡 Why Fablify

Claude Code can finish a change that looks right and still skip a test, edit a file it never read, or repeat a mistake from last week. Fablify adds the checks that catch these failures before you do.

* 🎯 **Evidence, not claims.** A Stop gate checks that tests ran before a change is called complete.
* 🔍 **Tests that are actually tested.** Replay and mutation testing flag tests that cannot fail.
* 🧠 **Lessons that stick.** Approved lessons from recurring failures come back in later sessions.
* 🎚️ **You pick the cost.** `lean`, `balanced` and `max` profiles trade verification depth for tokens.
* 📦 **Nothing to install but the plugin.** Standard-library Python only, no dependencies.

```mermaid
flowchart LR
    A[Brainstorm] --> B[Plan with acceptance criteria]
    B --> C[Execute and verify each step]
    C --> D{Tests and review pass?}
    D -- yes --> E[Done, with evidence]
    D -- no --> F[Debug the root cause]
    F --> C
    E --> G[Save approved lessons]
```

<br/>

## ✨ Features

* 📝 Turn an agreed scope into a plan with acceptance criteria and verifiable steps.
* 🧪 Run project tests before completion and check changed tests with replay and mutation testing.
* 🐛 Reproduce defects and verify root-cause fixes with regression tests.
* 🔍 Flag unread or missing file references and review changes against the acceptance criteria.
* 🌿 Try independent implementations in disposable Git worktrees and apply a verified result.
* 📚 Save approved lessons from recurring failures and surface them in later sessions.

<br/>

## 🛠️ Install

Use Claude Code 2.1.323 or later and Python 3.9 or later. Fablify's Python
code uses only the standard library. Use a Git repository for change-aware
verification.

Enter these commands in Claude Code.

```text
/plugin marketplace add sofianehms/fablify
/plugin install fablify@fablify
```

<br/>

## 🚀 Run

Start in your project root with `/fablify:init`. Confirm the test command
and any optional lint command. Initialization runs the confirmed test
command before saving the configuration.

| Command | What it does |
| --- | --- |
| `/fablify:init` | Detect test and lint commands and save the confirmed configuration. |
| `/fablify:status` | Show the effective settings and recorded progress. |
| `/fablify:verify` | Run project tests and check for suspicious tests and surviving mutants when applicable. |
| `/fablify:brainstorm` | Clarify the goal, constraints, acceptance criteria, and exclusions. |
| `/fablify:plan` | Write a plan with acceptance criteria and short, verifiable steps. |
| `/fablify:execute` | Carry out the active plan and record progress after verification. |
| `/fablify:tdd` | Show a failing test, make it pass with a minimal change, and clean up with tests passing. |
| `/fablify:debug` | Reproduce a defect, test a hypothesis, and verify the fix with a regression test. |
| `/fablify:review` | Review the change against its acceptance criteria and verify fixes. |
| `/fablify:best-of` | Try independent implementations sequentially and apply one that passes project tests. |
| `/fablify:lesson` | Propose a lesson from recurring failures and save it as active after approval. |

### Profiles

The ranges are unmeasured estimates of token use relative to a session
without Fablify. Actual use depends on the work and the checks triggered.

| Profile | Default behavior | Estimated token use |
| --- | --- | --- |
| `lean` | Warn on suspicious tests and unread references, skip mutation testing, disable best-of, and review on request. | 1.05–1.3× |
| `balanced` (default) | Block the first applicable replay finding, suggest review after repeated failures, and make mutation testing available during explicit verification. Best-of defaults to two attempts. | 1.3–2× |
| `max` | Ask before edits with unread references, request review before plan completion, and allow mutation testing in the Stop hook. Best-of defaults to three attempts. | 2–4× |

Effort is fixed per skill. Switching profiles changes verification and review
behavior without changing the effort setting.

Best-of requires a clean Git worktree with an existing commit and a
configured test command. Pass a leading attempt count to override the
profile default, up to three or the configured maximum, whichever is
lower. The workflow stops at the first independently verified candidate.
Use `--all` to evaluate every attempt and compare multiple passing
candidates before picking a winner. Applying the winner stages its
changes in the original worktree.

### Configuration

Edit `.fablify/config.json` in the project root. Project settings override
profile defaults, and the project's profile takes precedence over the
plugin's profile option. This example uses `null` to leave the test and lint
commands unset and keeps the Stop gate enabled with a three-block limit.

```json
{
  "profile": "balanced",
  "test_cmd": null,
  "lint_cmd": null,
  "stop_gate": {
    "enabled": true,
    "max_blocks": 3
  }
}
```

The annotations are in the surrounding prose because the file uses strict
JSON. Use initialization to set and check a project test command.

Set `execute.subagent` to `true` in the project configuration, or request
delegation when running the plan, to give each step a fresh implementer.
Steps run in order, and the main context reruns each step's verification
before marking it complete. The default is `false`.

### Uninstall

Enter this command in Claude Code.

```text
/plugin uninstall fablify@fablify
```

Project data stays in `.fablify/`. Save any plans or lessons you want to keep
before removing that directory.

<br/>

## 📊 Benchmark

Coming soon. A benchmark will measure how much Fablify closes the gap between
Opus and Fable on observable errors, along with its token cost. No results are
published yet, and the token ranges above remain unmeasured estimates.

<br/>

## 🧪 Develop

Run the standard-library test suite from the repository root.

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -t .
```

GitHub Actions runs the suite on Linux and macOS with Python 3.9 and 3.13,
and validates the plugin and its installation lifecycle.

<br/>

## 🤝 Contribute

Report problems through GitHub Issues with the affected version, steps to
reproduce, and relevant output. Open pull requests against `dev` and use
Conventional Commits.

<br/>

## 🔒 Security

The Git-backed Stop gate skips verification outside a Git repository when a
test command is configured. With no test command, the enabled gate can still
check the transcript for success claims without test evidence. Configured
test and lint commands run with your permissions.

See [What this plugin runs](docs/WHAT-IT-RUNS.md) for the hook inventory,
file writes, and known limits. See the [security policy](SECURITY.md) for
installation precautions and private vulnerability reporting.

<br/>

<a id="credits"></a>

## 🙏 Credits

* **[Sofiane Hoummass](https://www.github.com/sofianehms)**: creator of the project.

* [Superpowers](https://github.com/obra/superpowers) inspired the planning and TDD workflows.
* [SuperClaude](https://github.com/superclaude-org) inspired command-based workflows.
* [Spec Kit](https://github.github.com/spec-kit/) inspired the progression from specification to tasks.
* [GSD](https://github.com/gsd-build/get-shit-done) inspired saving progress in project files.
* [TDD Guard](https://github.com/nizos/tdd-guard) inspired the pre-edit TDD check.
* [Groundtruth](https://github.com/vnmoorthy/groundtruth) inspired the Stop gate.

<br/>

## 📄 License

[MIT](LICENSE)
