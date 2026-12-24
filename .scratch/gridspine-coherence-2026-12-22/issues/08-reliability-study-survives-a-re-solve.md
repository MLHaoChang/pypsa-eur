<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 08 A reliability study still reads current after a re-solve changes the capacities

Status: ready-for-agent
Size: M
Review: GK A + GK B
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, re-run by the review: `repro/E/test_e2.py`
Related: Blocked by 01

## What

A solve does not move `network_revision`, the counter `edited_since` compares. A Monte Carlo result of 24.0 h stayed "not edited" after a good re-solve; a fresh run gives 4.09 h. The Monte Carlo also starts after an infeasible solve, on the old capacities, and reads current.

## Fix and acceptance

Record which solve a study read, for studies that use solved capacities, and compare it. Start is gated by issue 01's check.

- [ ] A re-solve that changes capacities marks the study out of date; one that reproduces them does not have to
- [ ] A start on a kept or failed run is refused or labelled as issue 01 decides

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/study_state.py:184`, `routers/results.py:1926`
