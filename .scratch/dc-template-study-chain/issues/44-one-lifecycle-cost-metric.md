<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 44 One lifecycle-cost metric

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: none
Size: M
Wave: W0
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

One lifecycle-cost definition, written once and shared by planning (20), mix comparison (21), dispatch modes (26), scenarios (31) and the report (34).

Terms: annualised CAPEX, fixed and variable OPEX, fuel, replacement, discounting, and cost of unserved energy where the study uses it. Today NPV, LCOE, LCOS and `cost_totals` use different term sets. The new function wraps them so each caller gets the same split and the same total.

## Acceptance

- A worked example (hand-computed) matches to the cent
- The template's total equals the sum of its terms for every caller (test)
- Planning, dispatch, scenarios and the report call this one function (grep test)
- The discount rate and the currency year are inputs, shown in the output
- Existing finance tests stay green; any changed template total is reported before and after

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/finance/*`, `services/cost_totals.py`, `services/finance/replacements.py`, new `services/study_chain/lifecycle_cost.py`

## Guided / Expert surfaces

- Guided: total cost with a four-line split
- Expert: every term by technology and year

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
