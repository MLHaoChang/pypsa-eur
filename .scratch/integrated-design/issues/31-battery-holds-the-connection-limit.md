<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 31 A battery counts at the grid connection only with a stated control

Status: needs-info; decided by the owner (BATTERY-RELIEF-2), GK A2 (10) confirms the package and the three questions below
Size: M
Review: GK A2, GK GridSpine (the control's record), GK app if a page changes, second pass; the owner sees the list before the merge
Blocked by: GK A2's answer

**Goal:** One rule everywhere: a battery relieves a limit (branch, transformer, grid connection) only through a stated automatic control. Without one it does not count there, and the figure with its help stands beside.

**Why:** the simulation lets a battery help today as soon as the connection is full. GK A2 (10) ran two cases on master 05ac647b, with a load of 80 MW, a battery of 20 MW and 100 h, 400 draws, 1 % unavailability and 6 h repair for each unit that fails:

| Case | With battery (today) | Without |
|---|---|---|
| Two import Links of 60 MW, either can fail | 0.76 h/yr | 175.37 |
| One import Link of 60 MW that never fails, plus a genset of 20 MW that fails | 6.84 h/yr | 86.12 |

**Owner, 22 December (BATTERY-RELIEF-2):** the same rule at the grid connection, also when a genset trips while the connection is full. This replaces the proposal "existing figures stay, the assumption is named".

## The rule

1. **Connection up, load above what is left:** the battery gives nothing without a stated control. The cut is the missing power.
2. **No supply from outside (connection out, island, or a part of the site cut off):** the battery covers missing power within its power and energy, as today.
3. **With a stated control:** it helps, with the control's own chance to fail. The record is the one of issue 07, condition 11 (a to h), built here once: branches or connection it protects, response time, chance to fail, each with a source; no default "yes".
4. The figure with its help stands beside the result, never in a target, a curve or the verdict.

## Package (proposal)

Its own PR, not in P0 and not in P4: it changes figures of an engine that is in use. P0 and P4 then read it.

Files: `services/adequacy/mc.py`, `mc_zonal.py`, `link_supply.py`; the control's record; the readers that show the figure.

## Measured: which templates change

22 December, master 05ac647b, `repro/battery_held_templates.py`: outage simulation, sizes as shipped and after the template's own solve, the same draws under both rules. In h/yr; per period for staged ones.

| Template | Battery counted, as solved | Today | New rule | Why |
|---|---|---|---|---|
| Data centre | none | 1.03 | 1.03 | the solve builds none; the UPS is not counted |
| Data centre, staged | 0.6 MW from 2030, 0.9 from 2035 | 0.00 / 0.14 / 0.42 | the same | too small to matter |
| Hydrogen | 20 MW | 2.02 | 2.02 | the connection of 200 MW never fills |
| Hydrogen, staged | 20 MW | 2.97 / 2.59 / 2.70 | the same | as above |
| Ammonia, staged | 20 MW | 0.42 / 0.43 / 0.41 | the same | as above |
| Concentrator, staged | 11 MW from 2030 | 9.91 / 0.00 / 0.00 | the same | the battery helps only while the grid is out |
| Microgrid, single and staged | 13.5 MW, 12 to 21 | 0.23; 0.13 / 0.00 / 0.00 | the same | no connection in use |
| Hybrid plant | - | not run | not run | no load; its goal is export |

With the shipped sizes nothing changes either (run for the data centre, single and staged, hydrogen and ammonia). The spec's data-centre sets move by at most 0.01 h/yr, and only without an extra generator; the choice stays.

**So no figure of a shipped template is expected to move; projects of users can,** when the connection is small beside the load. The two cases above stay as tests.

**Not covered by this count:** the certificate's own path with feeders (run for the data centre only, on P0's simulation), the grid area behind the import Link (`mc_zonal.py`), the stress scenarios, the firm capacity a battery is credited with (ELCC, reserve margin). The builder's list covers them.

## Questions to GK A2 (10)

1. **Planned use.** The load is above the connection with nothing failed and the battery covers the peak by schedule. That is no relief after a fault. Proposal: that part still counts, the rest does not. In the templates it makes no difference.
2. **Firm capacity.** The battery's credit in ELCC and in the reserve margin follows the same simulation. Proposal: same rule, same PR, or the two contradict each other.
3. **Package** as above?

## Tests, each with a mutant that fails it

- Both cases of the table: held gives the figure without help; with a control that never fails, today's figure.
- One connection drawn as import Links and as transformers gives one result.
- Connection out: the battery helps as today, byte-identical.
- A site without a connection in use: byte-identical.
- A control that fails with a stated chance lies between the two figures.

## Before the merge

A table of all nine templates, before and after, for every place that shows a figure from this simulation. The coordinator takes it to the owner.
