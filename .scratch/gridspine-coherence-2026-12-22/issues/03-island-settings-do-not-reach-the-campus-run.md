<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03 Island settings edited after the draft never reach frequency or short circuit

Status: ready-for-agent
Size: M
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, B re-run by the review: `repro/B/test_b2.py::test_side`, `repro/E/test_e4.py`
Related: ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/14

## What

Genset inertia, start time and battery droop live twice: in `island_config.json` and in the campus file. Saving the first does not update the second, and `_stale` does not watch it. Changing H from 1.5 to 6 s, start from 10 to 60 s and droop from 4 to 1 % left the frequency events identical, and the study read fresh. After a redraft RoCoF went from -1.38 (fail) to -0.50 Hz/s (pass). The reverse edit would hide a failure.

## Fix and acceptance

One source of truth: write the changed blocks into the campus file on save, as the tuning and control-strategy applies already do, and pin the island settings in `_stale`.

- [ ] An island edit marks the run out of date, and the re-run uses it
- [ ] Every write path (form, chat, tuning, control strategy) leaves both files equal

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/campus_electrical_service.py:1402, 2308, 2545`

## Comments

Plan review, 2026-12-22: the gatekeeper's conditions for 02 and 03 (Q1-Q3, R1-R10) and the owner's two decisions are in the comments of issue 02. For this issue: Q2, R2, R5a, R6, R9, R10. It is the second PR, on top of 02.
