<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E7 — The chain

State: **started.** Master 0f35efbb. Harness: `harness/e7_lib.py` (client), `e7_order.py` (steps started too early), `e7_chain.py` (all steps in order, every reader dumped), `e7_lole.py` (enumeration).

Projects: `eh_ipp_hybrid` (ipp), `eh_datacenter` (dc), `eh_microgrid` (mg), as shipped, site at 52 N 8 E.

## Findings

| # | Rank | Finding |
|---|---|---|
| [E7-01](issues/e7-01-power-flow-crash-marks-the-solve-failed.md) | C | The AC power flow crashes on dc and mg, marks the solve failed and blocks the workbook |
| [E7-02](issues/e7-02-screening-ignores-the-connection-link.md) | A | The reliability screening ignores the connection link: 0.0 against 138.55 h/yr on mg |
| [E7-03](issues/e7-03-out-of-date-never-clears.md) | B | After an edit of a load, PV or wind unit, "out of date" never clears |

Known, not filed again: the server process ended when a report was made while a campus study ran (matches #3122); opex differs between report and workbook (shared walk 12); out-of-date not marked everywhere (shared walk 17).

## (a) Started before the first solve

| Step | ipp | dc | mg |
|---|---|---|---|
| Any run without a site location | refused, names the location | same | same |
| COPT screening | nothing (204) | **a figure, 0.066 h/yr, without the units still to be sized and without a note** | **a figure, 0.0 h/yr, same** |
| Campus draft, campus run | refused, names the solve, then the draft | same | same |
| Control strategy | "not run", names the campus study | same | same |
| Investment case | refused, `not_solved` | same | same |
| Business case | refused, names its inputs | same | same |
| Workbook | refused, "nothing has been solved" | same | same |
| Report | refused, "nothing to report on" | **made** (content to be read) | **made** (same) |

## Open

(b) hand-off table with both numbers, finance included; (c) change test, undo, Save As, copy, export, import; (d) the way back; (e) one chain test per use case; Guided's own step list; input sources (SOURCE-FLAG-1).
