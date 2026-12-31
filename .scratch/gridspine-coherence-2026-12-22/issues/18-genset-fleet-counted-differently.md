<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 18 A genset fleet is several units in one check and one machine in the others

Status: needs-triage; partly done, checked 2026-12-30; left: Only the frequency check counts a fleet as separate units; the campus build, the oscillation check and the equipment schedule still treat it as one large set.
Size: M
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED: `repro/B/test_b5.py`, `b6_fleet_uif.py`
Related: `.scratch/dc-template-review-2026-11-24/issues/14b`

## What

For 30 MW made of 10 MW units, N+1 start removes 10 MW, but the unit trip and restart remove all 30 MW, SSTI treats it as one machine (0.31 against 0.08), and the schedule lists one 37.5 MVA set. Mostly conservative, so the likely effect is false failures.

## Fix and acceptance

Expand the fleet once, in `build_campus`.

- [ ] A fleet row and three separate rows give the same result in every check

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/ingest/campus.py`, `static/frequency.py:710`, `drivers/campus_study.py:1248`
