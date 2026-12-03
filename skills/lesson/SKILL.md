---
name: lesson
description: Propose one project lesson from recurring failures and ask the user to approve it.
disable-model-invocation: true
effort: low
---
# Lesson

Use `/fablify:lesson` from the project root. If the runner is not on PATH,
invoke `scripts/fablify-run` from the plugin installation by its absolute path.

1. Compute the UTC date 30 days ago as YYYY-MM-DD. Run
   `fablify-run lessons failures --since <YYYY-MM-DD>`. Look for a recurring
   failure kind, using repeated paths or test names to narrow the pattern.
   If there is no repeated pattern that supports a concrete rule, report that
   and stop.
2. Draft one actionable rule of at most 120 characters, a trigger describing
   when it applies, and an origin citing the recurring journal evidence.
   Save it as proposed with
   `fablify-run lessons add --rule <rule> --trigger <trigger> --origin <origin>`.
   Pass each value as one quoted argument. Stop and report any command error.
3. Show the proposed lesson's returned identifier, rule, trigger, and origin.
   Ask the user explicitly, “Do you accept this lesson? Reply yes to make
   it active.” Wait for their reply.
4. Only after the user explicitly replies yes to that proposal, run
   `fablify-run lessons activate <id>` with the returned identifier. Report
   the result. If the user declines or the reply is ambiguous, leave the
   lesson proposed.
