# Checks A0: five faults that can show a false pass

Session: session_01G7qCuk8EXhVb4GgJeq1hCR. Task plan: .scratch/integrated-tool-2026-12-31/ (track "Checks", task 02).

## State of the five fixes
All five were present on master cf449f89 (read in code, 2026-12-31). One PR each.

1. Cable without a loading figure passes: PR #3606, branch claude/checks-cable-loading, head b89ff885ec (#3256
   merged in). GK (2), UX, SECURITY and SECOND PASS OK at this head. Waiting for CI, then premerge.sh and
   "ready for batch" to the merge lead. 56/57 local; the one failure is #3256's and is fixed in #3383.
2. Weak split (share by connection size, archetypes.py, three places and the min-size warning): not begun.
   GK A2: a total of 0 is refused, not split; test 30 MW@0.5 + 10 MW@1 gives 25 MW.
3. Backup window: PR #3653, branch claude/checks-backup-windows, head ed29085abb (format-only commit after
   eafbbe77ec). Reviews asked at eafbbe77ec (GK A2, SP18, UX). CI running. No verdict flips on shipped DC templates.
4. Recording gap: PR #3655, branch claude/checks-recording-gap, head 9ae8560b6a. GK A2, SP18 asked. GridSpine
   asked (letter): the sample spacing in front of a time counts from a tenth of its limit (built), because
   always adding it breaks 4 exact-limit tests. CI running.
5. Unit trip (frequency.py): NOT this session's. Given to session_01G7qCuj9invhnxEKrcsCAq3; see its note.

Order kept here: 3, 4, 2.

## Unpublished
Nothing.

## Next
#3606 to batch when CI is green; #3653 and #3655 CI and verdicts; then fault 2.

## Follow-up from UX (not for this head)
Case in words with case_words ("N-1:T1" is a raw key), cable name once and in quotes, a next step, and the cause in
the joint optimisation's own out-of-date line.

## Files only this session should change now
The #3606, #3653 and #3655 branches.
