# Hours and N-1 cases whose load flow has no solution are dropped, so checks read PASS

Status: done (#3061); merged 2026-12-22, checked against master 2026-12-30
Severity: major
Review: GK A, high priority (their words)
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/gridcode/b_nonconverged.py`; not re-run by the walking session

## What is wrong

`static/campus_compliance.py:302` keeps converged hours only; `campus_flow.py:367-377` skips failed cases and `unconverged_hours` counts intact hours only. Peak x2.6: campus_voltage FAIL, 2x125 MVA recommended. Peak x3.2: both N-1 cases unsolved, campus_voltage PASS, 2x80 MVA recommended, unconverged_hours 0. When no hour converges, `idxmax` on an empty frame raises a raw ValueError (`test_service_repro.py`).

## Fix

Fail or unknown, naming the hour and the case; plain refusal when nothing solved. About 30 lines.

## Comments

Builder, 2026-12-22: Reproduced on master f11b1555 before the fix. The script needs its transformer arguments to get there: `b_nonconverged.py 3.2 40 16` leaves both N-1 cases of hour 3 unsolved (campus_voltage PASS, 2 x 80 MVA), `9 40 16` the whole hour, `2.6 40 16` solves (campus_voltage FAIL, 2 x 125 MVA). With its default arguments every case solves.

GK A (66), 2026-12-22, verbatim:

GK A (66): WALK-FIX-1 issue 06 plan, GO on rules 1–7 with U1–U6. Record this GO verbatim under ## Comments in the issue file (GK A (43)). Both readings of R4 and R5 are right. Add an edge test for R4: a record with fewer than two samples has no step, so its verdict is unknown with a named reason, never a crash.

U1 (rules 4 and 6, the recommendation): "2 x 80 MVA recommended" at x3.2, against 2 x 125 at x2.6, is the visible harm. The recommendation sentence itself carries "sized without N unsolved case(s)", not only the check's detail. A report or summary line that quotes the recommendation also shows that it is unknown. Test it on the x3.2 campus.
U2 (rule 2): pin the check-to-case map with a whole-dict literal, plus one test per check where only an N-1 case is unsolved and one where only the intact case is unsolved, so a check that reads the wrong set fails (GK A (60) 3: only cases the check counts).
U3 (rule 5): a test where q0 is a violation and the correction fails. It reads FAIL with q0's value named; today that case drops the violation.
U4 (rule 7): refuse before any write, through size_campus and the invest re-check. Assert the output directory has no file after the refusal, and that the message names the hours. A partly solved campus is not refused.
U5 (byte identity): the fully solved campus is byte-identical to master, compared against master's pinned bytes, not a run of the same code. Any pin you move is recomputed on master and on the base (GK A (49) 2).
U6: file rate_campus and size_compensation (both size from solved cases only) as one issue, high priority, citing GK A (59) 6 and this PR. mutants.py on the touched functions, survivors argued (GK A (63) 1). One release-note fragment per the PR. SAGC-1: the x3.2 and x9 campuses are template data, and the PR text names no client network.
