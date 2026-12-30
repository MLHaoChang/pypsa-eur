<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 11 AC power flow ignores the chosen slack bus and uses the unexpanded transformer

Status: done (#3346, #3367, #3501); merged 2026-12-29, checked against master 2026-12-30
Size: S
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, re-run by the review: `repro/A/a1_acpf.py`
Related: Two separate defects; two commits

## What

The slack choice is written to `buses.control`; PyPSA takes the slack from `generators.control`. Choosing A, C or B gives identical results from A, reported as A, C and B. The automatic pick ranks on `p_nom`, not the solved size.

A transformer grown by the solve keeps its per-unit impedance on the old `s_nom`: 60 to 95 MVA gives 0.905 pu, against 0.948 pu when stated as built. From 30 MVA the flow does not converge and the cause is not named.

## Fix and acceptance

Set the slack on a generator at the chosen bus, refuse a bus without one, and report the bus PyPSA used. Run the flow with the solved transformer rating and restore it.

- [ ] Three choices give three slacks, and the reported bus is the one used
- [ ] The grown transformer equals the same size stated as built; stored inputs are untouched after success and failure

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/ac_pf_service.py:191-237`
