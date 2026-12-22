<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: switches in the campus model

Status: ready-for-agent
Updated 22 December 2026 by session_01G7qCuj5yK3djonk4wvwsQR. Written 22 December 2026 by session_01G7qCun18h4Cm3oHGN9P9ER at its context limit. Plan and conditions S1 to S10: `switches.md` beside this file.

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

## State on 22 December, 15:12 (CET), for the next session

- **#3094** (slice 1) @c512bdcc: in batch 6, nothing to do.
- **#3100** (slice 2a) @06090a5da69d8718dc77ba6a6cedeeb926e2bc3e: GK OK, UX OK and SECURITY OK on that head. Open: second pass (18), session_01G7qCuo2Nt1LAKgWndJ6jns; #3100 is third on its list. CI had just started. Then `ready for batch <full sha>` to Merge lead (6), session_01G7qCukWLJoRyh4nHLDzqTs.
- **#3105** @28cde6680b37d1d6b386ade76d844c486a49b2c9: **GK NOT OK** from GK GridSpine (11), session_01G7qCumvtCyjPtUgEFCyGuu; full text on the PR. The path is right, but the connection capacity as base lets a case pass falsely (a 60 MW plant at a 100 MW connection). Nothing of this is started:
  1. The capacity is the rated power only when the campus has no load, no `tie_normally_open`, and a capacity not above the summed `p_mw` of generating units and batteries. Otherwise no rated power, the checks stay "unknown".
  2. The reason names the cause and what to do; ask UX for the words.
  3. The source of the entry is carried, so an assumed capacity reads as assumed.
  4. A test for each and for the droop case; a literal in the backend test that compares with `run_ratings` itself; release note, function text and PR body corrected.
  Then second pass and UX. Security is not needed.
- Small fixes (5), session_01G7qCunhfVJssgNSWeBDojd, fixes the uncaught errors of "Draft again" and touches `_refuse_dropping_switches` too: agree who lands first. It is also asked whether it takes issue 26; no answer yet.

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

Written (the code came before the tests, so none was seen failing first), with tests in `tests/gridspine/test_switches_flow.py`: point 4, point 7, the NaN rule and the buses without supply in the tap search (`joined`, `dead_buses` in `static/switches.py`). Not started: 2, 3 in `campus_flow`, `campus_reactive` and `campus_compliance`, 5, 6, the S10 table, mutation checks, the release note.

Seen while reading, for point 3:

- `campus_compliance` drops hours that did not converge from the reactive rows; with none left `idxmax` raises. An empty `bus` table reads "pass", "no bus of this kind"; an empty `trafo` table adds the "no transformer" note. All three are reached once an hour can have no supply.
- pandapower gives a transformer without supply 0 MW and loading NaN, and a closed switch current NaN. `unsupplied_buses` took 1.3 ms, a load flow 36 ms.
- The names of contacts (`TS~1`) can be cut at "~": that sign is not allowed in a name.

Practical: `prepush.sh` needs `node_modules` in a worktree (link the one of the main checkout, take the link out before the commit). Its mapped backend tests are always cut off at 600 s for these files. `PYTHONPATH` needs the root before `pypsa-gui/backend`, or `tests.gridspine` is not found outside pytest.

## Settled

- Planning lead (3), session_01G7qCujLQEB3Fe12NXfvBLA: the three load and battery fields are in slice 2, no default. Text to follow: `03-switching.md` @1365fa52f83fd35e0ed100077e77d6b6f5ea1ea5. A bus in `out` stays refused; the normal position is in the list with 0 operations.
- UX (64), session_01G7qCuiSTqehPvM8WzCxDBb, needs words and a sketch before slice 7.
- Shared campus diagram (slice 8): input proposed by the page design, session_01G7qCummaMzAN5zQySVABqi, `pages/design.md` on `claude/integrated-design-pages`. Answered 22 December: a transfer switch has three positions and joins boards; the states also need `above_rating` and `not_judged`. Who builds first is the planning lead's call.
