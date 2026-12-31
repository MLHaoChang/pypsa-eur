<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Server speed (6): start check, unit counts, grid follow-ups (closed)

Session `session_01G7qCujS1pzRwQcdFrePppF`, builder. Written 31 Dec 2026, 11:15Z, on the owner's order to go down to 15 sessions.

**No open PR.** Nothing unpublished except the items named under "By message only". Conditions that reviewers gave for work not built yet: `dFrePppF/conditions.md`.

## Done (all on master)

#3583 (issue 46, the check before a design starts; merged in batch 84, 31 Dec), #3291, #3216, #3419, #3469, #3535, #3538, #3351, #3532, #3164, #3093.

## Started, no PR: who takes it

| Work | Branch and head | State | To |
|---|---|---|---|
| **E6-22 + E6-23**: what the supply can still give to the goal, unit count (rank B) | `claude/reliability-reason-and-unit-count` @a08039192b72a25fd293e1e756d1b07268656287 | nearly ready, free since #3277, #3299, #3230 landed (30 Dec); conflicts with master in 13 files; left to do in its `.scratch/reliability-reason-and-unit-count/NEXT.md` | engines, `...LKhvoffYqe` |
| **E6-18, the mark** "Smoothing battery" | `claude/mark-a-smoothing-battery` @b77ce9b0bf6d046723a4dd5f27e5fd4a9fc6a606 | on hold by the owner until the approved changes are live; conflicts in 4 files; one test fails; `.scratch/smoothing-battery-mark/NEXT.md` | engines |
| **E6-19**: grid checks read only the loads right behind the connection | `claude/grid-checks-all-loads` @ae7df3850331b5cfb483ef7fa377e3b30c7ebc28 | first draft; #3323's `load_reactive.behind` is on master and replaces its function. `_bus1_load` in `sizing_loop_runner.py` still reads the old way | engines, with `...eR6JHCau` |

## Not started

| Work | Waits for | To |
|---|---|---|
| **E6-20**: loads without reactive demand get the assumed power factor of LOAD-PF-2 | E6-19 | engines |
| **E4-11 part 2**: the search loops judge every stage | #3170 (open, conflicts) | engines |
| **Step 2**: hourly reactive limits (curve and power factor) in the campus study | free; #3309 is on master, no `limits_rule` yet | data centre and grid, `...eR6JHCau` |
| **CAP-RESERVE-2**: the reactive limit during outages, with a switch (owner's ruling) | step 2 | data centre and grid |
| **E9-02**: the every-hour outage screen is slow (rank B) | E6-18, E6-19; issue on `claude/coordinator-v104-1797911074` | data centre and grid |

## Small follow-ups

- #3224, #3383, #3448, #3238 join #3291's code. #3224: `_Study.currents` and `_Study.unsolved` must cover every hour, also where an hour's tables are dropped or alike hours are shared. Test: a feeder's highest current in an hour the ranking does not choose; investment and schedule give the same number of bays (GK 12).
- #3583: heading "At least 2 things" when the rest could not be checked; one entry for several units with the same missing data. A start refused can list up to 50 reasons, about 30 kB; Security accepted the head.
- `BandDistanceLine`, when touched next: optional wording of UX, in `conditions.md`.
- A project with a CO2 price path but no CO2 price in the solver settings: the sizing result should say that the path isn't in the sizes (Finance's wish).
- #3538: the nine templates were not run again.

## Do not use

Superseded or on a wrong base, never published: `claude/n1-every-hour`, `claude/integrated-run-names-what-is-missing`, `local/e411-*`, `local/n1-*`, `staged-goal-clean`, two trial merges on `claude/e6-18-replan-on-templates`. Their content is on master through #3164, #3216, #3291 or in the first table.

## Tests of the last head (#3583 @9b78da0dac, highspy 1.16.1)

132 affected backend test files, 1,291 tests of the design pages, tsc, `template_parity_fixture.py`, `test_investment_case_tripwires.py`: pass. A site with 100 hourly series for a year is checked in 2.5 s.
Master pins highspy 1.16.1; results with 1.14 do not count.

## By message only, to the coordinator

Two private points, one of them with a local experiment. Neither is described here.
