<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: switches in the campus model

Status: ready-for-agent
Written 22 December 2026 by session_01G7qCun18h4Cm3oHGN9P9ER at its context limit. Plan and conditions S1 to S10: `switches.md` beside this file.

## Slice 1: PR #3094, `claude/campus-switches`, head c512bdcc09591a35bb91332c431f7bb0aba9ccae

- GK GridSpine (7): OK on that head (comment on the PR).
- Waiting for: Security (14), session_01G7qCuiPp6L8uoeexymAxFr (asked); the second pass (asked for by the hand-off message if not yet posted); CI.
- All OKs and green CI on the head: `ready for batch <full sha>` to the merge lead named in the brief.
- `prepush.sh` passed on that head. Mutation check: 294 mutants; two survivors left, both explained in the PR body.

## Slice 2a: `claude/campus-switches-2`, stacked on slice 1, work in progress, no PR

Slice 2 is split so that each PR stays near 1,500 lines. 2a: file key, net, the one gate, load and battery fields, "Draft again". Every study and the save still refuse a file with switches, so no half-finished state reaches a user. 2b: load flow, groups, taps, voltage check, dead buses.

Written, and the existing tests I ran still pass (`test_switches`, `test_campus`, `_flow`, `_run_pin`, `_island`, `_series_capacitors`, backend `test_equipment_schedule`). **No new test is written yet, and the full suites have not run.**

- `schema/switches.py`: `refuse_switches(spec, reader)` is the gate, `SWITCH_READERS` the allow-list (module names); `check_load_interruption`; `contacts`.
- `ingest/campus.py`: `build_campus(spec, reader=None)` refuses unless the caller passes its `__name__` and is on the list. New on `Campus`: `switches`, `interlocks`, `branches`, `load_interruption`.
- `static/switches.py`: `with_position(campus, position, out=())`.
- `drivers/campus_study.py`: the raw reads of `campus.yaml` now go through `_run_campus_spec`, which holds the gate.
- `equipment_schedule.build` calls the gate. `_refuse_dropping_switches` stops "Draft again" (S7).

To do for 2a:

1. Tests, each shown red without its rule: the gate at every entry (`build_campus`, `load_campus`, `check_campus`, `prepare_campus` before it writes, `_run_campus_spec`, `aggregate`, `freeze`, `select_assets`, `select_assets_milp`, the schedule); the net (open, closed, transfer switch, a 12-character name); a bus that only an open switch reaches builds, a bus that no position reaches is refused; `with_position`; S7 (ends in 422, file unchanged); S8; no switches = same `params` and net as before.
2. The guard test of S4: every module that reads transformers or cables (`.trafo`, `.line`, `["transformers"]`, `["cables"]`) is in a table with how it is covered, or on the list; every `build_campus(..., reader=...)` caller is on the list. `ranking/campus.py`, `static/island_hours.py`, `cable_r.py`, `planning_criteria.py`, `strength_outages.py` and `views_grid.py` belong in the table; I have not checked the last four one by one.
3. S10: byte-identical per template, with the table in the PR body.
4. Glossary entries. gridspine has no glossary yet (`GLOSSARY-MAP.md`); ask GK where they go.
5. `load_interruption` is stored but nothing reads it, and nothing tells a user that. No page offers the fields before slice 7.
6. GridSpine 02 (`merge_campus`, branch `claude/gridspine-coherence-02-03-campus-follows-solve`) is not on master. Whichever merges second adds the check that a bus, transformer or cable named by a switch or an interlock is not removed.

For 2b:

- When a module joins `SWITCH_READERS`, a campus with switches can reach functions that take a built campus. Those that are not on the list must refuse it too; the gate reads a description today, so it needs a form for a built campus.
- `pandapower.topology.unsupplied_buses(net)` is a candidate for dead buses from the topology (S5); not tried.
- `campus_compliance._voltage` passes a bus with voltage NaN, and a NaN that comes first hides a later 0.5 pu. Reproduced on master 05ac647b only with both transformers taken out by hand: I found no campus that reaches it today.

## Settled

- Planning lead (3), session_01G7qCujLQEB3Fe12NXfvBLA: the three load and battery fields are in slice 2, no default. Text to follow: `03-switching.md` @1365fa52f83fd35e0ed100077e77d6b6f5ea1ea5. A bus in `out` stays refused; the normal position is in the list with 0 operations.
- UX (64), session_01G7qCuiSTqehPvM8WzCxDBb, needs words and a sketch before slice 7.
