<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 12 Results › Investment case › Participants shows party ids and unitless money; the IRR "%" wraps

Status: needs-triage; partly done, checked 2026-12-30; left: Participants now show by name, but money has no currency and the finance date fields still name assets by id.
Blocked by: none
Source: UX 43's OK on #2489 @a8fbb374 (non-blocking note); shot `.scratch/site-commercial-ux/shots/k1/5g-guided-participants-link-light.small.png`.
Review: UX.

## Problem

- The Participants result table (`ValueFlowsView`, in `pypsa-gui/frontend/src/pages/results/InvestmentTab.tsx`) names parties by id (`capex_supplier`, `om_contractor`, "(ipp)") instead of their names, and its money columns carry no currency or unit.
- Guided Results shows an IRR as "8.0" with the "%" wrapped onto the next line.
- Also seen in the same review: the Expert Finance tab's COD fields name assets by id ("COD, bess", "COD, pv_plant").

## What done looks like

Parties by their names (the designer's `name`, falling back to the id in words), money columns in the one money notation with their unit, the IRR and its "%" on one line, and COD fields by asset display name. Light and dark shots.
