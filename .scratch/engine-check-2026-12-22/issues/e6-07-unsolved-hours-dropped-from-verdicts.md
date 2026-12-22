<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-07 — Hours whose load flow has no solution are dropped, and the grid-code table passes

Status: needs-triage
Rank: A
Area: E6

## What is wrong

The compliance rows and transformer sizing use solved hours only. An hour with no solution is often the worst one (overload, voltage collapse). The table neither fails, reads `unknown`, nor names it. Transformer sizing counts unsolved intact hours in `unconverged_hours` but still says adequate; unsolved outage cases are not counted. The run-evidence gate catches only an unsolved re-check with measures.

## Reproduction

`repro/e6/e6_07_unconverged.py 12` (run from the repo root with `PYTHONPATH` = the repo root and `pypsa-gui/backend`; argument `1` gives the base case).

Demo campus; the 2040 load is raised from 40 to 480 MW.

| Figure | Base | 480 MW in 2040 |
|---|---|---|
| 2040 hours solved | 4 of 4 | 0 of 4 |
| Reactive, both voltages, transformer | pass | **pass** |
| Transformer loading | 58.3 % (2040) | 52.0 % (2030) |
| Transformer adequate / size | yes / 63 MVA | **yes / 50 MVA** |

Second route: 480 MW through a 50 MVA transformer is over 900 %. The case is extreme on purpose; a weak grid reaches the same state at a lower load.

## Who sees it

Campus study compliance table, transformer table, schedule rating.

## Line at fault

`gridspine/static/campus_compliance.py` 179 and 302; `gridspine/static/campus_flow.py` 366-376.

## Fix

With any unsolved hour or outage, a pass becomes `unknown` and the detail names the hours; a fail stays. Transformer `adequate` follows the same rule.

## Test

The 480 MW case must have no pass in the rows that rest on the load flow. It fails today, so it stays out of the suite.
