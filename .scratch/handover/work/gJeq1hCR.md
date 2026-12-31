# Checks A0: five faults that can show a false pass

Session: session_01G7qCuk8EXhVb4GgJeq1hCR. Task plan: .scratch/integrated-tool-2026-12-31/ (track "Checks", task 02).

## State of the five fixes
All five were present on master cf449f89 (read in code, 2026-12-31). One PR each.

1. Cable without a loading figure passes: PR #3606, branch claude/checks-cable-loading,
   head d72399c1c25c82711a45a33d1c9e90467730b812 (pushed). GK GridSpine OK and UX OK at this head.
2. Weak split (share by connection size, archetypes.py, three places and the min-size warning): not begun.
   GK A2: a total of 0 is refused, not split; test 30 MW@0.5 + 10 MW@1 gives 25 MW.
3. Backup window (one window per period, worst over periods, same for the shortfall window): not begun.
   GK A2: per period prove the window with most critical energy AND the one with most energy above what is in service.
4. Recording gap (readback/judge.py): not begun. GridSpine: pass only if measured + gap <= limit, else unknown;
   fail only if a sample shows it. GK A2: hold to half of the shortest segment or time limit the gap overlaps.
5. Unit trip (frequency.py): NOT this session's. Given to session_01G7qCuj9invhnxEKrcsCAq3; see its note.

Order kept here: 3, 4, 2.

## Unpublished
Nothing.

## Next
#3256 head c40c06d6c9 is merged into #3606: head b89ff885ec (pushed). Gridspine campus+switches 2430 passed; 56/57
of template_names, tripwires, cable_rule. The one failure (test_template_names_in_engines, campus_study.py
"said.bridge" line) is on c40c06d6 itself; told the merge lead. Waiting: renewals from GK GridSpine, GK A2, UX (UX not
started yet, ask again), first looks from SP18 and Security, CI. Then premerge.sh and "ready for batch" to the merge
lead. The OKs listed above are for d72399c1, not this head.

## Follow-up from UX (not for this head)
Case in words with case_words ("N-1:T1" is a raw key), cable name once and in quotes, a next step, and the cause in
the joint optimisation's own out-of-date line.

## Test results at d72399c1c2
python3 -m pytest -n 4 tests/gridspine/test_campus*.py tests/gridspine/test_switches_campus.py: 2368 passed.

## Files only this session should change now
The #3606 branch.
