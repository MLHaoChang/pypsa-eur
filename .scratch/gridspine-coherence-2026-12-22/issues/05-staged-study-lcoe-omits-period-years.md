<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 05 The study's cost per MWh is about 7 times too high on staged projects

Status: done (../../finance-engine/05-hub-report-cost-per-mwh.md)
Size: S
Review: GK A + GK B
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED on the study's own functions, re-run by the review: `repro/C/s3_staged_solve.py`. The full study was not run
Related: ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/11, 26, 30 (other figures, same period weighting)

## What

`served_energy_mwh_from_network` weights energy with `snapshot_weightings` only; the cost covers the horizon. The staged data-centre template gives 541.7 against 75.9 EUR/MWh. The same function drops fixed-value loads when any load has a series, and sums loads of every carrier (`repro/C/s2_lcoe_staged.py`; no shipped template shows a wrong figure from this).

## Fix and acceptance

Weight with `period_utils.snapshot_weights` on the cost's own basis, and take demand from the adequacy demand reader. It changes a headline figure on staged projects; the owner approved the correction.

- [ ] Staged template before/after in the PR body; single-year templates byte-identical
- [ ] A network mixing fixed and series loads, and one with a hydrogen load, give the electrical demand

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/adequacy/eh_report.py:406-422`, `eh_study.py:344, 358`

## Comments

**2026-12-22 · Owner answer, relayed by the coordinator.** Correct it now, under FIX-FIRST-1. The session "Build · Study cost and LCOE" builds it with the audits' staged cost findings.
