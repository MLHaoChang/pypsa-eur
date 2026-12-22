<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 22 Island checks take minutes for a day and do not finish for a week

Status: needs-triage
Size: M
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED: `repro/B/test_b5.py`
Related: Performance session

## What

With seamless and UPS-bridged islanding on one worker, 24 hours took 41 s for the checks and 165 s for the cuts. 168 hours was stopped at 590 s, unfinished.

## Fix and acceptance

Profile first. Agree with the Performance session who takes it.

- [ ] A week finishes within a stated time with unchanged results

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/static/island_hours.py`, `services/campus_island_cuts.py`
