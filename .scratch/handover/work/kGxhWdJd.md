# GK A2 (14): state note

Session `session_01G7qCukHXsgV2UEkGxhWdJd`. Gatekeeper for the engines (reliability, loops, optimisation), the grid calculations (GridSpine) and finance. Reviews plans and PRs, posts verdicts, pushes no code. State: 1 Jan 2027, 04:55Z. Replaces the note of 31 Dec. Grid and finance checks: `b6KvCYQb.md` and `kBFeoGDB.md` beside this file.

## Posted on 1 Jan (CI not checked by me)
- OK: #3392 @0aa5e421 (GK, finance), #3408 @9c13d1f8, #3699 @4d5a679b, #3508 @e936884f, #3385 @fbf41969, #3416 @0f0ad461 (GK, finance), #3680 @e607636e, #3692 @32078cb4 (GK, finance), #3760 @4a182cb3, #3766 @efdb5856.
- NOT OK: #3594 @0bcbc9bc, three asks in comment 8271174443 (CX-124).

## Open, in order
1. #3385, #3497 and #3508 come together after batch 97, with the lines their joins changed. #3508's three join points: comment 8271073636.
2. #3594 after CX-124, then its join with #3408, #3680 and #3296 in `frequency.py`.
3. #3336: GK and finance on its new head.
4. 256,000 simulated years (`claude/more-simulated-years`), after #3385 and #3416. Check: searches keep 64,000 in their own constant, a line on the run time before the start, and the nightly journey's time for the staged microgrid (900 s today, 51 minutes measured by the builder).
5. #3680 with #3296: the second to land takes `EVENT_RULE` 7; git shows no conflict. Joined head to me.
6. Second diesel PR: 1,100 h until failure counts only while a set runs; "poorly maintained" comes with it.
7. Renewals when they move: #3473, #3404, #3304, #3231, #3560, #3628, #3273, #3170, #3279.

## Later points without an issue
- Stopped solves: the investment case's comparison site, a sensitivity step and a bundle step still take a stopped unit-commitment plan (`.scratch/time-limited-solves/` issues 01 to 03, on #3766's branch). The source test doesn't see them, because they import the solve under another name.
- `_import_capacity` leaves out links the site built itself (finance, after #3692).
- Excel check: a workbook that names a missing part, or a row with an extension entry, is refused now (#3760).
- `adequacy.demand.lp_demand_frame` takes about 75 s for 2,000 loads on three stages of 8,760 h (measured by the builder of #3608).

## Plans with GO
The conditions are in this file's version of 31 Dec (`git show f61dcd255f:.scratch/handover/work/kGxhWdJd.md`) and stay valid. Since then approved: #3314, #3328, #3331 and failed starts (#3385).

## How I test
One file at a time with HiGHS 1.16.1, the pinned version. Before an OK: the test files the PR touches, a comparison of test names with master, a trial merge, and own cases against an independent calculation.

## Files only I should change
None in the repository.
