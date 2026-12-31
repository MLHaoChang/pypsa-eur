# gJeq1hCR: Checks task 02 (false passes). Closed 31 Dec ~11:45Z (WRAP-UP)
Takes over: session_01G7qCunEoU4EQ21Nzw9RPkd (#3606, #3653, #3655, #3677).

## Open PRs
1. Cable without a loading figure: #3606, head b89ff885ec. GK, UX, SP18, SECURITY OK.
   premerge: waits for claude/batch-1228-171 to land; own tests skipped, needs the batch's full test.
   Merge lead told. Next: premerge again once batch 171 has landed. The 1 local failure
   (test_template_names_in_engines) comes from #3256 and is fixed in #3383.
2. Weak-grid split: #3677, head 5cc7a5c66b. UX OK. Missing GK A2 and SP18 (both asked), CI. Guards green.
3. Backup window: #3653, head eef6db1f8b. GK, UX, SP18 OK; label lands-in-batch.
   Next: premerge, report to the merge lead.
4. Recording gap: #3655, head 70618d9fc5. SP18 OK. GK NOT OK, one small ask: in judge.py drop the
   sample spacing in front of a time from the PASS branch (and the ramp's line), keep it for a fail,
   say at FRONT_SHARE that it only turns a fail into unknown; two pass cases in test_judge_gaps.py
   become passes. GridSpine accepted option B with conditions (message of 10:48Z): where a time
   STARTS at a value read from samples, the gap in front of the start makes it longer and is added
   (threshold FRONT_SHARE); test it. Not checked against the code. No GridSpine OK yet.
5. Unit trip (fault 5) belongs to another session.

## Unpublished
Nothing. Worktrees wt-backup, wt-gap, wt-split are clean and pushed.

## Follow-up (can wait)
UX wordings on #3653 (see its PR body) and three on #3677 (UX comment there).

## Known limits
The pre-merge script's overlap tests run on one core and take hours; PYTEST_ADDOPTS="-n 4" helps.
Ruff: CI uses 0.15.9. Six microgrid hub tests fail in this container on master too.
