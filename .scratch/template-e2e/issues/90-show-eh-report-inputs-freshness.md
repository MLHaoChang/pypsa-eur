<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The EH report's inputs freshness is not shown

Status: needs-triage
Type: task
Review: UX
Size: S
Source: te 52 hand-off (items 1, 4 and 6 builder; #2662, #2672), filed 2026-12-13

## What is wrong

`GET /results/eh_reference_design` returns `inputs_freshness` (three-valued: fresh,
stale, unknown; `services/adequacy/eh_report.py`, te 52 item 1, GK A conditions B1–B4),
which says whether the network the stored report was computed on is still the current
one. No frontend file reads it, so a report computed on an earlier network reads as
current in Guided and Expert.

## What is undecided

Where the stale and unknown states show (the EH report card, the Results source line,
or both) and their words; a UX question before building.
