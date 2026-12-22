<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E7-05 (B): Save As and a scenario copy lose the grid model and the grid equipment's cost

Status: needs-triage
Area: E7 chain, copies

Save As, a scenario copy and (by the same table) a snapshot leave out the whole grid study: the campus file, with every value the user typed in it, and the equipment the grid run bought. No message says so. The user can run the investment case again in the copy and gets a complete result without that equipment.

| Data centre, grid run with "buy equipment" on, investment case run again in each | First investment | IRR before tax | Grid equipment |
|---|---|---|---|
| Original | 28 117 913 EUR | -5.13 % | 5 items, 6 800 100 EUR |
| Export and import | 28 117 913 EUR | -5.13 % | 5 items |
| Save As | **21 317 813 EUR** | **-6.05 %** | **none** |
| Scenario copy | **21 317 813 EUR** | **-6.05 %** | **none** |

Before that second run the copy does mark the kept investment report out of date (`extra_assets`). After it, nothing is left that tells the two apart. A scenario is made to be compared with its base, so the comparison is off by the grid equipment.

Export and import keep the campus file and the equipment, but lose the results tables and the run's settings (`settings.json`: N-1, margin, grid code profile, tap control).

**Reproduce.** `harness/e7_grid_money.py dc`, then Save As and run the investment case in the copy.

**Line.** `services/project_contents.py:146`: every `campus_electrical/` file is carried by `{BUNDLE}` only. That was a decision about licensed grid-code documents ("stay with their licensee"); it also catches the user's own model.

**Known part.** `walkthroughs/e2e-2026-12-09/grid/issues/04d` asks this for `grid_code.json` alone.

**Fix.** Carry the campus file, its settings, the user's uploads and the purchase tables with Save As, scenario and snapshot; leave the documents out. Test: the table's four rows.
