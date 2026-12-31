# Checks A0: five faults that can show a false pass

Session: session_01G7qCuk8EXhVb4GgJeq1hCR. Task plan: .scratch/integrated-tool-2026-12-31/ (track "Checks", task 02).

## State of the five fixes
All five were present on master cf449f89 (read in code, 2026-12-31). One PR each.

1. Cable without a loading figure: PR #3606, head b89ff885ec, all OKs; labelled lands-in-batch 10:26Z (merge
   lead's batch). premerge.sh running, then "ready for batch" to the merge lead.
2. Weak split: worktree only so far, branch claude/checks-weak-split (share by connection size, total 0 refused);
   tests running, no PR yet. Changes the even-split pins in lc26 / flow / keep tests.
3. Backup window: PR #3653, head c7c92ded94 (SP18 and UX asks done). GK A2, SP18, UX re-read. CI running.
4. Recording gap: PR #3655, head 70618d9fc5 (SP18's two asks done). GK A2, SP18, GridSpine. CI running.
5. Unit trip (frequency.py): NOT this session's. Given to session_01G7qCuj9invhnxEKrcsCAq3; see its note.

Order kept here: 3, 4, 2.

## Unpublished
claude/checks-weak-split (in /home/user/wt-split, not pushed until its tests finish).

## Next
Fault 2 PR; #3606 ready-for-batch; #3653 and #3655 CI and verdicts.

## Follow-up from UX (not for this head)
Case in words with case_words ("N-1:T1" is a raw key), cable name once and in quotes, a next step, and the cause in
the joint optimisation's own out-of-date line.

## Files only this session should change now
The #3606, #3653 and #3655 branches.
