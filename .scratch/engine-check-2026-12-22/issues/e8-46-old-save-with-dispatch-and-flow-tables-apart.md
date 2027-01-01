<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-46 An old save with the dispatch in one file and flow tables in the other

Status: needs-info
Rank: B if confirmed
Review: GK GridSpine + second pass
Blocked by: #3081
Builder: fresh session
Source: second pass (17) on #3081, 25 December 2026, from reading only

## Problem

An old save can hold the dispatch in `results_state.pkl` and flow tables in `network.nc`. The check of the saved solve then judges the dispatch, but a planning study reads `network.nc`, so it may work on the flow tables.

## To do

1. Reproduce it with a project as an older version saved it. If the app can no longer read such a save this way, close with that evidence.
2. If it happens: the check and the study judge the same tables, or the source is refused with "solve and save again". No repair code for old projects (OLD-PROJECTS-1).
