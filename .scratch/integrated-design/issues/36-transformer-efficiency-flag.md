<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 36 Investment study: say when a chosen transformer misses the EU minimum efficiency

Status: needs-triage
Size: S
Review: GK GridSpine, UX

Four of the 110/33 kV units in the campus library (16, 20, 25 and 31.5 MVA) miss the Tier 2 minimum Peak Efficiency Index of Regulation (EU) No 548/2014, Annex I, Table I.7, as amended. New units placed on the EU market must meet it. Only the library's note says so. The investment table names the chosen unit and its cost and nothing about its efficiency (`gridspine/static/campus_invest.py`, `campus_investment.csv`).

## What to build

- The Peak Efficiency Index as a field of every transformer class in the library, not only of the 110/33 kV units.
- A flag in the investment table when the chosen unit misses the EU minimum for new units.

## Comments

- 22 December 2026: found in the review of #3127. It holds nothing up: none of the nine templates picks such a unit today.
