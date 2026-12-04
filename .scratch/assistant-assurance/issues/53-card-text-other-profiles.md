<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Checked-answer card text for the other profiles: no "; " chains, raw ids or repr figures

Status: ready-for-agent
Review: UX + GK B
Blocked by: 36
Size: L
Type: task
From: UX (39)'s plan GO for AA 36, scope (3); not blocking.

## Problem

AA 36 cleaned the shared scope, fact and partial lines and the investment-case, investment-lcoe and copt-screening notes and disclosures. The other profiles' notes and disclosures still chain clauses with "; " (about 190 sites in 24 modules under `pypsa-gui/backend/harness/*_calculations.py`, `storage_costs.py`, `solve_validity.py` and `calculations.py`), some name raw keys (for example "via co2_price"), and two still print figures with repr: the emissions CO2 price (`emissions_calculations.notes`) and the energy-balance carrier split (`energy_balance_calculations.notes`). The derived-claim lines (`derived.line`) and the observed-input lines (`assurance.py`, observed drafts) also print repr values and formula ids.

## Scope

One slice per profile family (branch and AC branch; carrier, curtailment, renewable share; lost load, balance, losses; emissions, system cost, price; storage, cycles, store dispatch, link flow; capacity, site import, grid readiness, time to power; solve validity). Each slice:

- rewrites the family's notes and disclosure into sentences with no "; " chain, no nested brackets and no raw id or engine key;
- shows measured figures through `harness/answer_numbers.py` (never ids, years or counts);
- adds its profiles to `CLEAN_PROFILES` in `pypsa-gui/backend/tests/test_aa36_card_text.py` and an end-to-end text test for one of them.

Derived and observed lines are their own slice: they print formula ids and user inputs, so GK B rules first on what they show.

## Follow-up (UX 41, #2389)

The shared header line "Requested snapshots (1 Jan 2025, 00:00–23:00)" (every profile, `harness/assurance.py` and `answer_numbers.window`) uses the bare word "snapshot" and a non-ISO date. It fits a shared-header slice, or PR3 if the header lives there. Not part of PR1 or PR2.
