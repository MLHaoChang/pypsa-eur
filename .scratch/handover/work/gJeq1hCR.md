# Checks A0: five faults that can show a false pass

Session: session_01G7qCuk8EXhVb4GgJeq1hCR. Task plan: .scratch/integrated-tool-2026-12-31/ (track "Checks", task 02).

## State of the five fixes
All five were present on master cf449f89 (read in code, 2026-12-31). One PR each.

1. Cable without a loading figure: PR #3606, head b89ff885ec, all OKs; labelled lands-in-batch. premerge.sh
   running, then report to the merge lead (session_01G7qCujeeqpxzhbrTjaevGt).
2. Weak split: PR #3677, head 5cc7a5c66b. Asked GK A2, SP18, UX.
3. Backup window: PR #3653, head eef6db1f8b (GK, SP18, UX asks done). Awaits re-reads.
4. Recording gap: PR #3655, head 70618d9fc5 (SP18 asks done). Awaits GK A2, SP18, GridSpine.
5. Unit trip (frequency.py): NOT this session's. Given to session_01G7qCuj9invhnxEKrcsCAq3; see its note.

Order kept here: 3, 4, 2.

## Unpublished
Nothing.

## Next
#3606 report; verdicts on #3653, #3655, #3677; then "ready for batch" for each.

## Follow-up from UX (not for this head)
Case in words with case_words ("N-1:T1" is a raw key), cable name once and in quotes, a next step, and the cause in
the joint optimisation's own out-of-date line.

## Files only this session should change now
The #3606, #3653 and #3655 branches.
