<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: switches in the campus model

Status: ready-for-agent
Updated 22 December 2026 by session_01G7qCuin8GtGXhoRscd86Hg. Written 22 December 2026 by session_01G7qCun18h4Cm3oHGN9P9ER at its context limit. Plan and conditions S1 to S10: `switches.md` beside this file.

## Slice 1: PR #3094, `claude/campus-switches`, head c512bdcc09591a35bb91332c431f7bb0aba9ccae

- GK GridSpine (7): OK on that head (comment on the PR).
- Waiting for: Security (14), session_01G7qCuiPp6L8uoeexymAxFr (asked); the second pass (asked for by the hand-off message if not yet posted); CI.
- All OKs and green CI on the head: `ready for batch <full sha>` to the merge lead named in the brief.
- `prepush.sh` passed on that head. Mutation check: 294 mutants; two survivors left, both explained in the PR body.

## Slice 2a: `claude/campus-switches-2`, stacked on slice 1

Code, tests and glossary (`gridspine/GLOSSARY.md`) done. Every study and the save still refuse a file with switches, so no half-finished state reaches a user.

- The gate is `refuse_switches(spec, reader)` in `schema/switches.py`, its allow-list `SWITCH_READERS`. The table of who reads transformers or cables, by module and for a campus file by function, is in `tests/gridspine/test_switches_campus.py`.
- `unfed_buses`: a bus must have a way to the connection point that the interlocks allow.
- `load_interruption` is stored but nothing reads it. No page offers the fields before slice 7.
- GridSpine 02 (`merge_campus`) is not on master. Whichever merges second adds the check that a bus, transformer or cable named by a switch or an interlock is not removed. Its session knows.
- UX (66), session_01G7qCuo5vSsVxFTLKPHe9qg: GO (from UX (65)) with the words of both refusals.

GK GridSpine (10) on 154366eb: three asks (a block beside `campus`, a battery's missing field, the guard for `refuse_switches`), done in c09f0944. Conditions for 2b:

- `ranking/campus.py` refuses by itself (done in c09f0944). It stays closed when the study opens.
- `campus_study` does not join `SWITCH_READERS` as a whole module. The reader is named per study.
- Functions that take a built campus and do not know switches refuse one that has them, before any reader joins the list.
- A bus that can be fed only while a healthy transformer is out has no supply in normal operation: with load on it the check fails. One test for exactly this case.

For 2b:

- Once a file with switches saves, "Draft again" ends (UX (65)): "... Copy them, take them out of the file and save it, select “Draft again”, then add them back."
- `with_position` takes no transformer or cable out of service; the caller does.
- `pandapower.topology.unsupplied_buses(net)` is a candidate for dead buses from the topology (S5); not tried.
- `campus_compliance._voltage` passes a bus with voltage NaN, and a NaN that comes first hides a later 0.5 pu. Reproduced on master 05ac647b only with both transformers taken out by hand: I found no campus that reaches it today.

## State on 22 December, night

- Order on master: #3094, #3100, #3112 (2b), #3118 (hours without a solution), #3114 (current through a switch), #3123 (slice 3, engine), #3125 (later checks, needs #3118 only), then the page PR of slice 3, `claude/campus-switches-3b`. #3105 stands alone.
- Master's batch 3 (#3113) brought its own check of hours without a load flow solution: `unsolved_cases`, `withdraw_unsolved`, `require_solved` in `campus_compliance.py`. It replaced `hold_back_unsolved` and `no_solution`. Hours with units without supply are not counted there; their reason comes from `Supply`.
- With slice 3 on master a file with switches saves and runs. `CLOSED_PARTS`, `closed_now` and `switches_now` in `campus_electrical_service.py` say what is still closed. Next: 3b (relays, sequence networks, harmonics, island), then the other closed studies, slice 7 (fields), slice 8 (diagram).
- Before any export learns switches: both contacts of a transfer switch stand apart in it, and `allowed_positions` is never called per hour (Security).

## State on 22 December, evening (older)

- **#3094** (slice 1) @c512bdcc: every OK, not merged yet.
- **#3100** (slice 2a) @06090a5da69d8718dc77ba6a6cedeeb926e2bc3e: every OK. Open: CI, and #3094 first. Then `ready for batch <full sha>` to Merge lead (7), session_01G7qCujeeqpxzhbrTjaevGt.
- **#3105** @57ffb913af145579f499126a72e0f1bd2690d2ff: UX (68) OK. Open: GK (12), second pass (18), CI.
- Small fixes (5), session_01G7qCunhfVJssgNSWeBDojd, changes `_refuse_dropping_switches` in its own PR after #3100 is on master, and takes issue 26.
- **The loading of a switch is its own PR**, `claude/campus-switches-2b-loading` on top of 2b, as point 5 below allows. Until then 2b's row `switch_loading` always reads "not evaluated".

## Slice 2b: `claude/campus-switches-2b`, on top of 06090a5d

**GO of GK GridSpine (10), 22 December, with eight conditions (below); (11) confirms it stands.** Points 1, 3 and 5 are accepted as proposed. The plan in short:

1. The save and every study stay refused in 2b; slice 3 opens the save and `size_campus` together, with the fault levels and the ranking.
2. `refuse_built(campus)`: every function that takes a built campus and does not know switches refuses one; a guard test lists them all.
3. Unit with power on a bus without supply: the hour and case give no figures (`converged` False), `no_supply` names buses, units and open switches. `campus_voltage` fails; other checks that would pass read "unknown"; sizing `adequate` False. Without power: "not evaluated", its transformers carry 0. A NaN voltage is a fail wherever it stands.
4. Joined buses count as one in groups, held groups, compensation bus and taps.
5. Loading of a switch from the current balance; in a loop or without a rating "not evaluated"; compliance row `switch_loading` only with switches. Its own PR if the slice passes 1,500 lines.
6. `solve_cases(control=...)` refuses switches until slice 3.
7. Security's condition: `unfed_buses` joins buses first.

Conditions of the GO:

1. **"No supply" is not "did not converge".** With `converged` False, every reader that names a load flow without a solution reads `no_supply` first and gives that reason. The hour counts in every total and never drops out as a skipped hour, also in the choice of the hours with the largest import and export.
2. **"With power"** means above `P_TOL_MW`. Decided per hour: a load entered at 0 in one hour has no power in that hour only.
3. **A transformer without supply in every hour is "not evaluated", not adequate.** 0 % loading may not read as a pass, and sizing keeps its rating.
4. **`refuse_built` refuses interlocks without switches too**, as the file gate does.
5. **The guard also covers functions that take a `net`** (planning screen, contingencies, short circuit). They cannot refuse for themselves, because a grid net may hold switches. List each one a campus path reaches, with the calling function that refuses.
6. **Switch loading** is a sum of complex currents (P and Q; all branches, loads, units and shunts of that side). Hand test with different power factors on the two sides. A switch that is not evaluated keeps the whole result from reading "pass".
7. **Closed coupler and N-1:** the 120 % test also with two transformers of different impedance, each against its own rating. One test of a closed coupler next to the connection point: `held_groups` takes in the joined bus.
8. **Transfer switch:** open, on the first and on the second source, not only the coupler. At least one test campus without a data centre (GENERIC-1).

From (11), where it is sharper than the list: "no supply" is its own state and is named first; no text says that the load flow did not converge. "Any other NaN is a fail" applies to an hour that converged; one that did not converge keeps its present wording. A loaded bus that is fed only while a healthy transformer is out fails, one test on exactly that. (10)'s text wins where the two differ.

"Any other voltage NaN is a fail" can change a campus without switches. The S10 table must show that no shipped template changes; if one does, report it before going on. If switch loading becomes its own PR, 2b says "not evaluated" for every closed switch until then.

**Written, with tests** (most code came before its tests, so few were seen failing first):

- `no_supply` in `static/switches.py`; `HourFlow.no_supply` and `.not_supplied`; `ReactiveResult.no_supply`; a column `not_judged` in both sizing tables, only with switches.
- `campus_compliance(supply=Supply(cases))`: nothing passes beside a cut hour, the campus voltage fails. `size_campus` does not hand it over yet: that is slice 3, with the save.
- `refuse_built(campus)` first in every public function that takes a built campus and does not know switches. The lists and the table of the net functions are in `tests/gridspine/test_switches_refusals.py`.
- Table per template (S10) against master 05ac647b: the nine campus templates give identical results, plain and with doubled transformers and on-load taps.
- In the loading PR: `switch_flow`, `rated_currents`, `HourFlow.switch`.
- The row `switch_loading` reads "not rechecked" with measures when compensation or another transformer size is recommended: they change the currents. `cable_loading` in `campus_invest.py` copies its status as is; that is older and open.

**To check with GK:**

- A bus or a transformer without supply in every hour keeps its row at "unknown". One that is without supply in some hours only is not named in the row.
- Switchgear also stops passing beside a cut hour, though its fault level does not come from the load flow.
- A bus that a closed switch joins to the connection point is judged by `pcc_voltage` only (`Supply.at_pcc`), in the taps and in the compliance alike. Point 4 of the plan does not name the compliance.
- In the loading PR: an open switch is named and does not keep `switch_loading` from passing.
- A line on dead buses has a current of NaN, not 0, so that no cable is chosen for 0 A.

For slice 3, readers that no campus with switches reaches today and that must read `no_supply` first (condition 1): `campus_invest.py` (`_failures`, "did not converge"), `campus_milp.py` (the message of an hour without a solution), `campus_study.py` (the tables per hour, the operating point of a period, the largest import and export hour). `size_campus` hands over `Supply(cases, at_connection_point(campus))`.

Seen while reading, for point 3:

- `campus_compliance` drops hours that did not converge from the reactive rows; with none left `idxmax` raises. An empty `bus` table reads "pass", "no bus of this kind"; an empty `trafo` table adds the "no transformer" note. All three are reached once an hour can have no supply.
- pandapower gives a transformer without supply 0 MW and loading NaN, and a closed switch current NaN. `unsupplied_buses` took 1.3 ms, a load flow 36 ms.
- The names of contacts (`TS~1`) can be cut at "~": that sign is not allowed in a name.

Practical: `prepush.sh` needs `node_modules` in a worktree (link the one of the main checkout, take the link out before the commit). Its mapped backend tests are always cut off at 600 s for these files. `PYTHONPATH` needs the root before `pypsa-gui/backend`, or `tests.gridspine` is not found outside pytest.

## Settled

- Planning lead (3), session_01G7qCujLQEB3Fe12NXfvBLA: the three load and battery fields are in slice 2, no default. Text to follow: `03-switching.md` @1365fa52f83fd35e0ed100077e77d6b6f5ea1ea5. A bus in `out` stays refused; the normal position is in the list with 0 operations.
- UX (64), session_01G7qCuiSTqehPvM8WzCxDBb, needs words and a sketch before slice 7.
- Shared campus diagram (slice 8): input proposed by the page design, session_01G7qCummaMzAN5zQySVABqi, `pages/design.md` on `claude/integrated-design-pages`. Answered 22 December: a transfer switch has three positions and joins boards; the states also need `above_rating` and `not_judged`. Who builds first is the planning lead's call.
