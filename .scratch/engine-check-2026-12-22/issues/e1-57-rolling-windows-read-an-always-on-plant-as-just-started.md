<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-57 Rolling windows read an always-on plant as just started

Status: ready-for-agent (session_01G7qCunu65TwcJf3FSH2pXE, right after E1-56)
Rank: A proposed, GK A decides
Found by: the builder of E1-54 on master 631971ac, 2026-12-24; not repeated by the coordinator

A study solved in rolling windows, with an always-on plant that has a ramp limit and any on/off unit of the same kind (generator or link). From the second window on PyPSA reads the always-on plant as just started.
- A ramp limit downwards: the window has no solution. 4 of 4 small cases (steam 10 MW, 20 % an hour, beside an on/off gas unit). The same cases solve in full, and in windows once the stored status of always-on plants is left unset.
- A ramp limit upwards only: the plan can break the limit, 2 of about 200 random plants. Since #3381 the app refuses such a plan and says so; it does not correct it.

**Do**
1. Leave the stored status of always-on plants unset between windows, or set it to "running"; GK A decides which. An on/off unit keeps its real status.
2. Stage by stage (myopic) solves have the same fault from the second stage on (found by the builder): the same fix and rule.
3. A solve rule for stored plans solved in windows that this can reach, no others.

**Tests:** the four cases in windows give the full solve's plan; a limit upwards only; links; an on/off unit's start and stop across a window's edge unchanged; a plan without on/off units unchanged.
