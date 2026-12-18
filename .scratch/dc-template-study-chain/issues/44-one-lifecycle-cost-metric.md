<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 44 One lifecycle-cost metric

Status: done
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

## Comments

- 2026-12-03, GK B (plan GO, finance area per GK-SPLIT-1), on conditions:
  - L1 `horizon_system_cost` equals master's with `==` on every template, flat and multi-period; an order-sensitive test is committed; finance NPV/LCOE byte-equal (the block only sits beside them).
  - L2 unserved energy found by the slack masks (carrier OR name), never a carrier list; a slack whose carrier is not `load_shedding` is tested.
  - L3 the rate-0, period-weighted path reproduces `run_simulation`'s figure under a user objective scale and uneven snapshot weightings.
  - L4 no double counting: a capital row sits in one term; a re-buy is either a lump or a continued annuity, never both; an asset with life < horizon is tested on each adapter.
  - L5 the rate's basis matches the cash's (nominal on nominal, real on real); `to_dict` states it; a mismatch refuses.
  - L6 unknown is never zero: network Guided "fuel" reads "included in operation" (None with a reason); an unmapped stream or missing input refuses with its name; the stream→term map is pinned; every total says what it excludes. Purchased grid energy is `variable_opex`, and the Guided fuel line says it excludes purchased electricity.
  - L7 `unserved_energy` states its basis (VOLL on the network, lost production in a finance case); a shortfall counts once.
  - L8 every block names whose cost it is and whether it is per year or discounted over the plan.
  - L9 every reader of the finance report is listed as unchanged or updated.
  - L10 mutants on `lifecycle_cost.py` and both adapters; survivors in the PR body.
