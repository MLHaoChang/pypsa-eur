<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Plan 5a: purchases and equipment schedule for a campus with switches

Status: needs-triage (plan for GK GridSpine; no code yet)
Read against master 01dbd662b0 by session_01G7qCuk8xvhhwBkrQwSDUeG. Base: #3256, #3272 and #3336 rewrite the same functions, so the code is written on #3336's head once it has landed (5b is built first).

## Slices (each about 800 lines or fewer without tests)
**5a-1** least cost: `campus_invest.py`, `SWITCH_READERS`, "purchases" leaves `CLOSED_PARTS`. **5a-2** joint optimisation and equipment schedule: `campus_milp.py`, `services/equipment_schedule.py`, "equipment schedule" leaves `CLOSED_BESIDE`.

## What each function does with "no supply"

| Function | Today | With 5a |
|---|---|---|
| `_study_hour`, `study_from` | `refuse_built` | gate removed; `_Study` gets `cut`: `[((period, hour, case), no_supply text)]`, read from `HourFlow.no_supply` and `ReactiveResult.no_supply` |
| `_failures` | "the re-solve did not converge at ..." for any unsolved hour | reads `cut` first: check `no_supply`, text of `hours_without_result`; "did not converge" only for hours that are not in `cut` |
| `select_assets` loop | a lost load flow ends the search as need "load flow" | `no_supply` in the intact case ends it at once as need "supply", unresolved, result not sound; nothing is escalated, as no candidate closes a switch |
| `_too_small` | an N-1 case without a solution, while intact has one, means "too small" | a case in `cut` is no reason to buy; the group reads "not judged with <unit> out: no supply", unresolved |
| `_needs`, transformers | sizes from the hours with a result | a group whose sizing row has a reason (`SIZING_REASON`, e.g. never supplied) becomes `NOT_JUDGED` with that reason: no purchase, no "keep" |
| `_needs`, `_cable_need` | `max()` over NaN | a cable with no current in any hour: `NOT_JUDGED`, `never_supplied("cable", ...)`; NaN hours never enter a maximum silently, they are counted |
| `_compliance`, `cable_loading` | worst by `idxmax`, "pass" below 100 % | hours in `cut` count as `hours_unsolved`; a cable never supplied makes the row unknown with its name; a pass needs every cable judged in every hour |
| `_cable_ith`, `_switchgear_need` | fault level of the normal position | worst position (below); a bus with `adequate` None and a reason (no supply anywhere, positions not all calculated) is `NOT_JUDGED`, never bought "to be safe" and never passed |
| `campus_milp` (`_evaluate`, `select_assets_milp`) | "the re-solve did not converge"; falls back to the least-cost result | `cut` first, in the same words; a point with `cut` is infeasible; a least-cost result with need "supply" is returned with that reason, without a comparison |
| `equipment_schedule.build` | `refuse_switches` | reads; rows as below |

`switch_loading` and `switch_fault_level` that fail are not bought here (a new switch as a candidate is its own package): each becomes an unresolved line "switch <name>: ... ; this study buys no switches", and the result is not sound.

## Which purchases may change the fault level

| Purchase | Changes it | Positions rechecked |
|---|---|---|
| transformer replaced or added | yes (impedance, parallel paths) | all |
| cable: new type or more runs | yes | all |
| STATCOM | yes (converter current) | all |
| capacitor bank, shunt reactor | no: IEC 60909 leaves shunts out; held by a test that compares the table with and without one | none |
| switchgear | no | none |

`study_from` takes the fault level from one helper: `campus_fault_levels` without switches (unchanged call), `position_fault_levels(...).buses` with switches. The helper keeps the last table per period with the key (transformers, cables, STATCOMs of the trial file, installed set) and calculates again only when the key changes. Time: I measure seconds per period on the test campuses with 2, 8 and 128 positions and put the table into the PR. Budget per run: positions x periods x changed iterations; above it the helper asks only the normal position and those with one operation, and every rated bus then reads "not judged: n of m positions not calculated" (the words of `not_calculated`). The joint optimisation linearises on the normal position only; its chosen point is always judged by the full helper before it may read feasible, else it falls back with the reason.

Groups: `trafo_groups` already follows the joined buses. An added unit goes between the buses of the group's first member and the row names them; a replacement keeps each member's own buses. `_failures` finds the group by member name, not by the bus pair.

## Equipment schedule and bays

A closed or open two-ended switch is one bay at each of its two buses (a coupler inside one board: one bay); a transfer switch has no bay. `_bays` in both files counts them only when the campus has switches. Each switch is a schedule row with rated current, short-time rating, governing position and flag; no library price exists, so it reads "not costed" and counts in `not_costed_count` (#3272). **Question for GK:** bay rule as above (recommended, a coupler is a panel of the board), or no bay for switches until BAY-1 is extended by the owner?

## Tests (written first, each seen failing)

- By hand, two sections with a coupler: open with load on the dead section (need "supply", no purchase, no pass, never "converge" in any text); closed (one group, 2 x 60 % and one out gives 120 %: bought, re-check passes). A cable dead in every hour: no purchase, row unknown; dead in one hour of three: hour counted, no pass.
- Fault level: a rating passed in the normal position and exceeded with the coupler closed gives a switchgear purchase naming the position; a transformer purchase that lifts the closed-coupler level over the rating is found in the next iteration.
- Positions above the budget: "not judged", sound False. Shunt purchase: table unchanged. Joint: same cases; feasible never with `cut`; fallback text.
- Schedule: bays with and without switches, switch rows, workbook digest unchanged without switches.
- The tables in `test_switches_campus.py`, `test_switches_refusals.py`, `test_switches_study.py` and `test_campus_switches_run.py` updated; mutants on `campus_invest`, `campus_milp`, `equipment_schedule`.

## Figures of the templates

Without switches: none may move (S10). Proof in the PR: for each of the nine campus templates, sha256 of `campus_investment.csv`, the cost, the compliance table, the joint result and the schedule workbook, before and after, on plain and on doubled transformers with on-load taps, as for #3188. No template has switches, so no template figure moves at all; a difference stops the PR.

## Left out
Issue 35 (the row reads "pass" on a site without a cable) moves figures without switches, so it stays its own PR. Buying or re-rating a switch. A picture of the schedule's two flags goes to UX with 5a-2.

## Comments

### GO of GK GridSpine, 31 December, on d815930e92 (read as a plan, no code run)

Answers: (1) an hour without supply ends as the unresolved need "supply"; the other needs stay, the result is not sound, the cost is marked as without what the supply would need and is never compared as the cheaper one. (2) Bays: a tie has one bay at each of its two buses; a coupler one bay in all, counted at whichever of its two sections is priced, once if both are; a transfer switch one bay at each source bus and none at the load bus. The bay current is the switch's largest current over all hours and cases, with the design margin; a switch in a loop or never supplied reads "bay current not checked"; a coupler is not doubled in parallel bays, above the bay's rated current it is unresolved. BAY-1 speaks of feeders only, so schedule and PR mark this as an assumption; the coordinator lists it for the owner. (3) 5b first. The base is #3336 and also #3224, #3383, #3606 and #3239: start when they are on master, or name in the PR what is still open.

Conditions:

1. `switched_over`: a transformer that stands alone, whose board a switch can put on another one, has no N-1 case. Its group and the one that can take over read "not judged with <unit> out: the position after switching over is not calculated", unresolved, not sound, never "keep". Test: two boards, open coupler, each transformer at 70 %.
2. A case in `cut`, N-1 included, keeps the campus voltage row a fail in the purchases' compliance; "not judged" is for the sizing of the group only.
3. Above the budget a calculated position that exceeds the rating still gives the need; only a bus with no fail reads "not judged".
4. The budget counts positions, never seconds; measured seconds only choose the number. The extra positions with one element out count too.
5. Key of the stored table: transformers with impedances and vector group, cables with type, length and runs, STATCOMs, installed units per period, the grid's fault levels, f_hz. `adequate` is worked out anew from the stored currents and the present rating. Test: a rating bought in iteration 1 passes in iteration 2 without a new calculation.
6. The cable's thermal limit reads the high end and the longest clearing time (#3239), over all positions, naming the governing position.
7. After each purchase the switch loading is solved again; a switch that goes over its rating through a purchase is an unresolved line.
8. An added unit goes between the buses of the group's first member; the row names the section it feeds.
9. Joint: the chosen point's switchgear and cables are priced at the worst position before its cost is compared. If the full check refuses the point, `finished` is False.
10. `cut` is decided per period (#3383): a switch or board that does not yet stand in a period is no lost supply.
11. A dead section without load is no fail and no need; its row says it was never supplied.
12. `switch_loading` or `switch_fault_level` without a rating or in a loop is unknown: unresolved.
13. No stored purchases of a campus with switches exist, so no digest has to make old ones stale: say so in the PR and show the digest covers any new module that decides a verdict.
14. Without switches: the table of hashes over the nine templates, plus one run with two investment periods.
