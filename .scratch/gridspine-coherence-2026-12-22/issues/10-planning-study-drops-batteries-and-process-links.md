<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 10 The planning study drops batteries and process links, and never checks the balance

Status: ready-for-agent
Size: S
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, a2 re-run by the review: `repro/A/a2_study.py`, `a7_e2e.py`
Related: none

## What

`tables_from_network` reads generators and loads only. An 800 MW battery (StorageUnit, or Store plus Links) leaves no row and no message: the load-flow slack goes to 870 MW against 31 MW of import in the plan. A 500 MW electrolyser Link gives -148 against +294 MW. The study ends "completed".

## Fix and acceptance

Refuse by name an element that injects or draws power and has no row, and check generation against load per hour. Mapping them to injections is a later slice.

- [ ] Each case is refused, naming the elements
- [ ] The plain IEEE 39-bus study is unchanged
- [ ] An hour whose imbalance exceeds losses is refused, naming the hour and MW

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/producers/pypsa_nodal.py:610-659`
