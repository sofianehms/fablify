---
name: init
description: Detect project test and lint commands and save the confirmed configuration.
disable-model-invocation: true
effort: low
---
# Configure the project

Run `fablify-run init detect` from the project root. If the launcher is
unavailable on PATH, use the absolute path to `scripts/fablify-run` in the
plugin installation.

Show the ordered test and lint proposals. Ask the user to confirm the exact
test command to run and save, plus any optional lint command or profile.
If there is no test proposal, ask for a project test command.

Run the confirmed test command once from the project root and show its
exit code and output. If it fails, stop and ask how to proceed. After a
successful run, call `fablify-run init write --test-cmd <command>`, passing
the full command as one argument. Include `--lint-cmd` and `--profile` only
when confirmed. Use `--force` only when the user confirms replacing each
existing setting supplied to that invocation. Report which settings were kept.
