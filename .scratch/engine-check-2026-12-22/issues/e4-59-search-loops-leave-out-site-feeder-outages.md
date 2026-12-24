<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-59 The search loops leave out outages of the feeders inside the site

Status: ready-for-agent (session_01G7qCumALoLRn49Kis2Nu95), after E4-40
Rank: A proposed, GK A2 decides
Found by: the builder of E4-40, on master, 2026-12-24

The loops that search for a plan do not count outages of the feeders inside the site; the study does. Reported for the guided microgrid run: a goal of 2 h a year is shown as met at 1.36 h, while the study adds 1.95 h for the hospital's feeders. (Hours as reported by the finder; they are to be measured again with the template's own price of unserved energy.)

**Do:** loops, study and the integrated run draw the same outages, from one list. A goal the loop calls reached is reached in the study of the same plan. If a feeder alone misses the goal, the loop says so by name and proposes no generator for it.

**Test:** guided microgrid with 2 h a year: the loop's hours equal the study's within the range, and the verdicts agree; one template without inner feeders unchanged. Engine revision: number from the merge lead.
