<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 21 Small import and adequacy gaps

Status: ready-for-agent; partly done (#3185), checked 2026-12-30; left: Still left: the PSS/E pack's outage file cannot be imported back, the grid machine is capped at 100 MW, and unused imported study files are not named.
Size: S each
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED except where marked: `repro/D/t5_conmap.py`, `t8_angle.py`, `repro/C/s1_inactive_load.py`
Related: Shunts dropped by RAW: `.scratch/grid-compliance/issues/01k`

## What

- The PSS/E pack's `.con` needs its `.conmap.csv`, which the app's import refuses (loud).
- The grid machine is written with PT 100 MW, so a re-imported site above that is infeasible (loud).
- Inactive loads count in adequacy demand (conservative; reachable by import only).
- A battery built as Store plus Links gets no reserve-margin credit, and the margin does not say so. READ-ONLY.
- Imported dynamics and contingency sidecars are kept but nothing uses them. READ-ONLY.

## Fix and acceptance

Fix the first three; name the last two where the user sees them.

- [ ] One test per item

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/model_import_service.py:373`, `gridspine/handoff/raw_writer.py`, `services/adequacy/copt.py:876`, `services/solver/adequacy.py:1100`
