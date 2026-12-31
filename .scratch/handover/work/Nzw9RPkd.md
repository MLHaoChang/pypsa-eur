# Builder that lands finished changes, session_01G7qCunEoU4EQ21Nzw9RPkd (as of 17:15Z)

Owner orders (16:52Z, via coordinator): this session closes once its PRs are with the merge lead; stop on "STOP 97".
No new package. Verdicts for the PRs below currently come to this session.

## Open: something is missing

| PR | Full head | Missing |
|---|---|---|
| #3665 | 42cc3c7b8615eaf77f9db035d9653ceafde53edd | UX and second pass OK; GK A2 and Security asked. Later button PR: UX points 3-5, the new sentence in the window, remove the two "no button yet" notes |
| #3655 | 2a5184d58e09d832b5e8fd1bc3fa7ecf1a963fdf | GK GridSpine OK; GK A2 and SP18 asked |
| #3653 | pushed 6e715ebd7c4598f6d88264670dc4d8efbf51dbb3; newer dcc9481cf15b1b5ba15cdda1e689a0cc53f070b5 on claude/checks-backup-windows-wip | local check, push; then second pass, GK A2, Security, UX |
| #3677 | pushed 5cc7a5c66befdc6fa28740252f49f8b58c15f76b; newer 1f63443c218356a22664f1310b739aef2139d039 on claude/checks-weak-split-wip | local check, push; then GK A2, second pass, Security, UX; say "replaces the even split (template-e2e 02c)" in the PR text. Contains #3301's head eea40d941e; engine revision 18 |
| #3667 | pushed 48c775095103c02207997d6bf3c209586d12f495; newer d9bcd2f25a0e61b6f1d7c5b25c0e8c01193e8e00 on claude/process-stops-in-plan-wip | local check, push; then GK A2, GK app, Security, SP18; PR text; write GK's ruling (d) (comment 8252830411) into the issue; mp-code-review and mutants on the new head (GK's (f)) |
| #3650 | pushed 645558b449e88164d16c996a2062e640f4c33d96; newer 09f2389443e3cc74bc953ad0c16b668d978d89bf on claude/new-battery-four-hours-wip | merge lead: do NOT push until the design batch (95) is in and the merge lead names the master commit; merge it once, one round of renewals. #3629 (ec76f2aef22897bf29541ea5d73b28b55be2fbf4) then lands unchanged |

## All approvals on the head (merge lead lands them)
#3701 1d821e6dd5, #3649 87d2b1aadd, #3668 15727a329c (only after or with #3224), #3617 670f69e4ad, #3622 4851ff3a9c, #3626 e739251fdd,
#3633 fef1226a3b, #3634 77e0a377ba, #3640 7bb771d3be, #3642 9663b7e1ec, #3644 0acea20ce6, #3648 03f6c94f68,
#3639 f7fb0d3d86, #3643 d4ab2b1d07, #3671 d8afdc04ce, #3690 e7182faba4, #3629 ec76f2aef2, #3631 1717495647,
#3657 129b70ad37, #3620 2b3aaa68c9. Merged: #3651, #3638, #3625, #3556, #3603, #3602, #3619.

## Not yet started (needs another owner)
- After #3639 is in: claude/stop-ends-solve-wip (a421a14e87), two small commits.
- Shape 10, claude/shape-need-goal @b3526272: open a PR once #3607 is on master (GK A2, GK app, SP18).
- #3594 goes last: merge master once after batches 88-90.
- After #3623 and the fixes are on master: tell the coordinator.
- #3626, only if pushed again: SP18's note (the new test also passes with the old code; check the new message text).
- #3627: Security's condition applies to the next PR on that text.
- claude/project-context-use-wip: do not build. claude/batch-1228-176 and -175 are the merge lead's.
