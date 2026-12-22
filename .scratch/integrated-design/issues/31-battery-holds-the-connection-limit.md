<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 31 A battery that keeps the connection within its limit already counts today

Status: needs-info; GK A2 (10) rules after BATTERY-RELIEF-1; the owner only if certified figures move
Size: S to count, M to change
Review: GK A2, GK GridSpine
Blocked by: GK A2's ruling

**Found by GK A2 (10),** 22 December 2026, master 05ac647b, `sampled_fleet` and `mc_adequacy`; it ran the cases, I did not. Hub load 80 MW, battery 20 MW and 100 h, 400 draws, 1 % unavailability and 6 h repair for each unit that fails:

| Case | With battery | Without |
|---|---|---|
| Two import Links of 60 MW, either can fail | 0.76 h/yr | 175.37 |
| One import Link of 60 MW that never fails, plus a genset of 20 MW that fails | 6.84 h/yr | 86.12 |

In the second case no branch is out: the genset trips, the connection would carry 80 instead of 60 MW, and the battery keeps it at its limit. So this concerns every grid-connected project with a battery, not only two Links.

## Proposal of GK A2 (10), not yet fixed

1. One rule: a battery relieves a limit (branch, transformer or connection) only through a control that watches that limit, whatever failed.
2. Existing projects: no figure moves silently. The figure stays, the result says "assumes that the battery is controlled to keep the import within the connection's limit", marked assumed, with the figure without that help beside it.
3. New network states (issue 07) start with the battery held unless the control is stated.
4. Off the grid it does not apply: a lost unit is missing power there, and a battery covers it within its power and energy.

## To do

- Count the shipped templates whose figures depend on it, with before and after. Not checked yet.
- Both cases above become tests.
- The worked examples in `../spec.md` for the data centre use a battery behind a grid connection and carry the same assumption.
