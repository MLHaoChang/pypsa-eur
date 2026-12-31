# An imperfect PowerFactory CSV gives a 500 instead of a refusal

Status: done (#3061); merged 2026-12-22, checked against master 2026-12-30
Severity: minor
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

walk, live HTTP (`repro/walk/p5.py`)

## What is wrong

POST readback with '----' in a cell, a duplicate bus, a UTF-16 file or an empty file: 500. One blank vm_pu: accepted as 38/39, `worst` names BUS_01 rather than the blank bus, and `GET figures/19/vm` then answers 500.

## Fix

Planned for this PR. GK A: GO with R1-R7, recorded below.

## Comments

GK A (66), 2026-12-22, verbatim:

WALK-FIX-1 gridspine plan, GO with R1–R7. Record this GO and R1–R7 verbatim under ## Comments in the issue file before review (GK A (43)).

Your question: item 2 goes in this PR. A false PASS is the worse defect. Reproduce it yourself red-first on judge_pack before the fix, and don't rely on the subagent's run.

R1 (item 1, named refusals): ContractError names the file, the row or bus, and the column for each shape. Shapes: "----" or non-numeric, non-finite, a blank vm_pu (a blank in a compared quantity is refused, never skipped, GK A (60) 5), a duplicate bus, an empty file, and an undecodable encoding (name the encoding expected). One test for each, plus one asserting the right bus for "worst" on a case where the old code named the wrong one.
R2 (no new refusals of good files, GK A2 (11)): files master accepted still pass, including a UTF-8 BOM, CRLF and a trailing blank line if the reader accepted them before. Run every existing PF read-back fixture and keep the exact copy at 39/39.
R3 (the HTTP text): check what each route that calls these readers turns ContractError into. It must be a 4xx carrying the named text, never a 500 and never the parent's generic text (GK A (62) 2). The figure endpoint gets the same test.
R4 (item 2 rule): "ends early" means the record's last time < t_end_s − max(record step, case DELT), with the step read from the record. Never a fixed number. A record that stops less than one step short keeps today's verdict; test both sides of the bound (GK A (59) 2).
R5 (item 2 verdict): truncation only withdraws a PASS. A violation seen before the record stops stays FAIL. An unknown verdict is never counted as passing in any pack or campus aggregate (GK A (59) 6), so show the aggregate's handling with a test. Tests: a truncated tripping plant gives unknown with the named reason; a truncated plant that fails before the cut stays FAIL; a truncated good plant gives unknown; a full record is unchanged.
R6 (no flips): run every existing pack read-back fixture and golden test at the head. A fixture whose record ends within one step of t_end must not change verdict; list any that do in the PR body.
R7: mutants.py on the touched functions, survivors argued (GK A (63) 1). One release-note fragment. SAGC-1.

The issues you file: send me those touching raw_writer and the RAW (PT/PB, ZSORCE, the STATCOM as a PV machine, X = 0 ties, the .seq impedance) for ruling when they are planned. Treat "unsolved hours and N-1 cases dropped from the campus compliance verdict" as high priority, because it is a coverage gap read as compliant (GK A (59) 6). Also note #3038's open item: write_raw ignores line and transformer switches.
