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

## State on 22 December, 15:55 (CET), for the next session

- **#3094** (slice 1) @c512bdcc: every OK, not merged yet.
- **#3100** (slice 2a) @06090a5da69d8718dc77ba6a6cedeeb926e2bc3e: GK, UX, SECURITY and SECOND PASS OK on that head. Only CI is open (13 runs queued). When green, and after #3094: `ready for batch <full sha>` to Merge lead (7), session_01G7qCujeeqpxzhbrTjaevGt.
- **#3105** @b4106c00e222f211002f88debf0d7384d09bd3c4: the four asks of GK are done and the body is new. Open: UX (68), session_01G7qCujqkKtcD8jjoJiBoJm, was asked for the words of the reason by message and has not answered; then GK (11) again, second pass (18), session_01G7qCuo2Nt1LAKgWndJ6jns, and CI. GK and the second pass were not asked yet.
- Small fixes (5), session_01G7qCunhfVJssgNSWeBDojd, was told: it changes `_refuse_dropping_switches` in its own PR after #3100 is on master, and it takes issue 26.
- The `Session:` lines of the three PRs name session_01G7qCuin8GtGXhoRscd86Hg: put yours there.

## Slice 2b: `claude/campus-switches-2b`, on top of 06090a5d, no PR yet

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

**Written, with tests** (points 1 to 7 and the eight conditions; most code came before its tests, so few were seen failing first):

- `no_supply`, `switch_flow` and `rated_currents` in `static/switches.py`; `HourFlow.no_supply`, `.not_supplied` and `.switch`; `ReactiveResult.no_supply`; a column `not_judged` in both sizing tables, only with switches.
- `campus_compliance(supply=Supply(cases))`: nothing passes beside a cut hour, the campus voltage fails, the row `switch_loading`. `size_campus` does not hand it over yet: that is slice 3, with the save.
- `refuse_built(campus)` first in every public function that takes a built campus and does not know switches. The lists and the table of the net functions are in `tests/gridspine/test_switches_refusals.py`.
- Release note `claude-campus-switches-2b.md`.

**Open, in this order:**

1. The gridspine suite on this branch. It was started and stopped at 14 to 29 % with no failure. The files on switches pass, and the campus flow, compliance, reactive and taps tests passed before `refuse_built` went in.
2. The backend tests of the campus service.
3. The table per template (S10) against master. For a voltage that is NaN: does any shipped template change? If so, report it before going on.
4. `scripts/coord/mutants.py` on `static/switches.py`, `campus_flow.py`, `campus_compliance.py`, `campus_reactive.py`, `campus_taps.py`, `schema/switches.py`, with `--base` at the head of #3100.
5. `mp-code-review`, then the PR, stacked on #3100: about 1,620 changed lines against 2a, 1,000 of them tests. If that is too much for GK, switch loading is the part to split off.
6. GK (11), second pass (18), UX (68) for the words of `no_supply` and the states of a switch. Security is not needed: the file format does not change.

**To check with GK:**

- A bus or a transformer without supply in every hour keeps its row at "unknown". One that is without supply in some hours only is not named in the row.
- Switchgear also stops passing beside a cut hour, though its fault level does not come from the load flow.
- An open switch is named and does not keep `switch_loading` from passing.
- A line on dead buses has a current of NaN, not 0, so that no cable is chosen for 0 A.

Seen while reading, for point 3:

- `campus_compliance` drops hours that did not converge from the reactive rows; with none left `idxmax` raises. An empty `bus` table reads "pass", "no bus of this kind"; an empty `trafo` table adds the "no transformer" note. All three are reached once an hour can have no supply.
- pandapower gives a transformer without supply 0 MW and loading NaN, and a closed switch current NaN. `unsupplied_buses` took 1.3 ms, a load flow 36 ms.
- The names of contacts (`TS~1`) can be cut at "~": that sign is not allowed in a name.

Practical: `prepush.sh` needs `node_modules` in a worktree (link the one of the main checkout, take the link out before the commit). Its mapped backend tests are always cut off at 600 s for these files. `PYTHONPATH` needs the root before `pypsa-gui/backend`, or `tests.gridspine` is not found outside pytest.

## Settled

- Planning lead (3), session_01G7qCujLQEB3Fe12NXfvBLA: the three load and battery fields are in slice 2, no default. Text to follow: `03-switching.md` @1365fa52f83fd35e0ed100077e77d6b6f5ea1ea5. A bus in `out` stays refused; the normal position is in the list with 0 operations.
- UX (64), session_01G7qCuiSTqehPvM8WzCxDBb, needs words and a sketch before slice 7.
- Shared campus diagram (slice 8): input proposed by the page design, session_01G7qCummaMzAN5zQySVABqi, `pages/design.md` on `claude/integrated-design-pages`. Answered 22 December: a transfer switch has three positions and joins boards; the states also need `above_rating` and `not_judged`. Who builds first is the planning lead's call.
