<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 40 The page does not name the common-cause groups that the Monte Carlo leaves out

Status: ready-for-agent
Size: S
Review: UX; GK A for the words
Source: review of #3502, 2026-12-29; read in the code, not reproduced in the app. GK A2 (14) asked for the issue.

## What

`ram_inputs.apply_to_fleet` leaves out a whole group when one member, such as a feeder, is not a unit that the Monte Carlo samples. The result carries the names (`common_cause_not_in_fleet`), but no file under `frontend/src` reads them. The user sees only "k of g common-cause groups modelled".

## Acceptance

- [ ] The page names each group left out and says why, next to "k of g groups modelled".
- [ ] The workbook and the report are checked for the same gap.
- [ ] Nothing shows when every group is modelled, or on an older result without the field.

## Files

`pypsa-gui/backend/services/adequacy/mc_loop_runner.py`, the Monte Carlo result sections under `pypsa-gui/frontend/src/pages/results/`
