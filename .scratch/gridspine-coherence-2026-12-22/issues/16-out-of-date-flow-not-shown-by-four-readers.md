<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 16 Four panels do not say that the flow behind them is out of date

Status: ready-for-agent
Size: S
Review: GK B + UX
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED: `repro/E/test_e3.py`, `test_e4.py`, `test_e7.py` (the SCUC case uses a placeholder record)
Related: ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/15

## What

After a value edit the energization timeline and cooling plant say `fresh`, because they compare table shape only. `/results/scuc` ("Cover the loss of a unit") sends no out-of-date header. After a grid-code change the investment case applies the campus equipment with `stale` False.

## Fix and acceptance

Use the flow's own verdict in the first three, and include `_grid_code_changed` in the fourth.

- [ ] Each reader says out of date after the edit, and not after an unrelated one

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/dc_energization_timeline.py:182`, `dc_cooling_plant.py:715`, `routers/scuc.py:33`, `services/campus_electrical_service.py:1910`
