<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 31 A battery counts at the grid connection only with a stated control

Status: ready-for-agent, builder session_01G7qCujZiBEkeCEKka7LKRG waits for a place; plan to GK A2 (12) first. Decided by the owner (BATTERY-RELIEF-2)
Size: M
Review: GK A2, GK GridSpine (the control's record), GK app if a page changes, second pass; the owner sees the list before the merge
Blocked by: -. Merges before P0's PR 2

**Goal:** One rule everywhere: a battery relieves a limit (branch, transformer, grid connection) only through a stated automatic control. Without one it does not count there, and the figure with its help stands beside.

**Why:** the simulation lets a battery help today as soon as the connection is full. GK A2 (10) ran two cases on master 05ac647b, with a load of 80 MW, a battery of 20 MW and 100 h, 400 draws, 1 % unavailability and 6 h repair for each unit that fails:

| Case | With battery (today) | Without |
|---|---|---|
| Two import Links of 60 MW, either can fail | 0.76 h/yr | 175.37 |
| One import Link of 60 MW that never fails, plus a genset of 20 MW that fails | 6.84 h/yr | 86.12 |

**Owner, 22 December (BATTERY-RELIEF-2):** the same rule at the grid connection, also when a genset trips while the connection is full. This replaces the proposal "existing figures stay, the assumption is named".

## The rule (GK A2 (10), 22 December)

1. **Every import connection out, or off the grid:** power is missing, the battery counts within its power and energy, as today.
2. **Something out, at least one connection up, load above what is left:** held. It gives only what it would have given with nothing out.
3. **Nothing out and the load above the connection:** planned peak shaving, counts. The same amount still counts in an hour of case 2.
4. **Battery in a section that is cut off:** counts there. A UPS and other load-side batteries stay as today (no hourly discharge credited).
5. **Two Links that are one connection** (`physical_connection`, issue 24) go out together: case 1.
6. **Stated control:** counts with its own chance to fail; the figure without it is given too. The record is the one of issue 07, condition 11 (a to h), built here once.
7. **The grid drawn as a generator without an import Link:** the engine cannot tell which limit is meant. The result says so and names it, never silently "counted".
8. **Staged project:** the connection's schedule in each period is the limit.

Recharging stays as it is, never by cutting load. The figure with its help stands beside the result, never in a target, a curve or the verdict. Each figure says how the battery was treated (P0's point 19).

## Package

Its own PR in the simulation's dispatch step, before P0's PR 2: P0, the loops, the sweeps, the capacity credit and S4 read the same step. Files: `services/adequacy/mc.py`, `mc_zonal.py`, `link_supply.py`; the control's record; the readers that show the figure.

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

**Not covered by this count:** the certificate's own path with feeders (run for the data centre only, on P0's simulation), the grid area behind the import Link (`mc_zonal.py`), the stress scenarios, the firm capacity a battery is credited with (ELCC, reserve margin). The builder's list covers them or names them as not counted.

## Data centre with an added battery

Shipped sizes otherwise, in h/yr, 60,000 draws, the same for all columns (`battery_held_templates.py`). GK A2 (10) agrees after correcting its script (7.49, 17.47, 6.60 held).

| Added | With help | Held | Battery removed |
|---|---|---|---|
| 20 MW battery | 7.73 | 7.74 | 18.24 |
| 5 MW battery | 17.31 | 17.32 | 18.24 |
| 5 MW genset, 5 MW battery | 6.92 | 6.92 | 15.00 |

**Withdrawn, do not quote:** "7.5 to 18.7", "17.5 to 18.7" and "6.6 to 15.5". That script read the grid as up in every hour. What does move: small sites with the connection at its limit, as in the two cases at the top.

## Firm capacity (GK A2 (10))

- **ELCC** goes through the same dispatch step: same rule, same PR.
- **The reserve margin** is a row in the solve, so it can change sizes. Without a control the battery counts there only for the planned part (the load above the connection with every unit available), off the grid in full. Count first whether any template's size moves. If this makes the PR too large to review, it becomes a second PR right after, and until then the result names the difference.

## Tests, each with a mutant that fails it

- Both cases of the table: held gives the figure without help; with a control that never fails, today's figure.
- One connection drawn as import Links and as transformers gives one result.
- Connection out: the battery helps as today, byte-identical.
- A site without a connection in use: byte-identical.
- A control that fails with a stated chance lies between the two figures.
- **A hand case in which both the genset and the connection can fail,** with a mutant that treats the grid as always up. GK A2's first script had exactly that fault.

## Before the merge

A table of all nine templates, before and after, for every place that shows a figure from this simulation. The coordinator takes it to the owner.
