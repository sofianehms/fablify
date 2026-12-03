---
name: debug
description: Reproduce a defect, test a single hypothesis, and verify a root-cause fix with a regression test.
effort: high
---
# Debug

Work from the project root. If the runner is not on PATH, invoke
`scripts/fablify-run` from the plugin installation by its absolute path.

1. Reproduce the defect. Record the command, its actual output, and the
   expected behavior. If the defect cannot be reproduced, report what you
   observed and leave the diagnosis open.
2. Form one hypothesis that explains the observed behavior. State what
   observation would support or disprove it before testing.
3. Test the hypothesis with a focused observation and record the result.
   If the evidence does not support it, revise the hypothesis and repeat.
4. Add a regression test for the confirmed defect before changing production
   code. Run `fablify-run tdd red`, passing the changed test paths if needed.
   Show the failure output and confirm it fails for the defect you reproduced.
5. Fix the confirmed cause. Run `fablify-run tdd green` and show that the
   regression now passes.
6. Run `fablify-run verify`. Report the actual result and any remaining failures
   before declaring the defect fixed.
