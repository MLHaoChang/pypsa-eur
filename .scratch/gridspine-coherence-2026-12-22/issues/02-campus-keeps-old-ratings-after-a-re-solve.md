<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 After a re-solve the campus study keeps the old ratings and reads fresh

Status: ready-for-agent
Size: M
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, re-run by the review: `repro/B/test_b1.py`
Related: `.scratch/dc-template-review-2026-11-24/issues/28` (wording only)

## What

"Run the grid checks" drafts the campus file only when none exists, so a later run combines old MVA with the new dispatch. After doubling one genset and adding a 30 MW genset and a 25 MW battery, neither new unit was in the study and `stale` was False. Fault level at the IT bus was 17.7 kA against 25.4 kA in a fresh draft (medium-voltage bus 9.4 against 16.3 kA), so switchgear can be chosen too small. Up to 9.8 MW of the hourly balance was missing.

## Fix and acceptance

`services/campus_island_cuts.py:184` (`refresh_ratings`) already does the refresh, but only the island-cuts loop calls it. At run, compare the campus units and ratings with the network. Refresh the ones that were drafted; keep a rating the user typed and name the difference; refuse when a built unit is missing.

- [ ] The re-solved case gives the redrafted fault levels, or is refused naming the units
- [ ] A user's own edits to the campus file survive
- [ ] The hourly balance closes, or the run says by how much it does not

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/drivers/campus_study.py:352`, `services/campus_electrical_service.py`, `services/campus_island_cuts.py`

## Comments

From issue 12, 2026-12-22: the draft now states the hourly balance in its notes (`_balance_note` in `gridspine/producers/campus.py`). That line is not renewed after a re-solve; the run-time balance this issue asks for can call the same function.
