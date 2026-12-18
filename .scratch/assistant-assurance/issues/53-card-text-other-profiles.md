<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Checked-answer card text for the other profiles: no "; " chains, raw ids or repr figures

Status: done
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

## Done (PR1 #2389, PR2 #2397, PR3 #2401, PR4)

PR4 reworded the derived-claim card line (plain claim name, rounded inputs through `answer_numbers.figure`; formula id and exact value stay in the receipt) and the observed lines and footers in `harness/assurance.py` (rounded values, no ";" in footers or the unsaved-inputs clause).

## Follow-ups (not done)

1. Paired follow-up: ISO date for `answer_numbers.window()` plus frontend `readableWindow` (UX 41 ruled PR3 word-only; header reads "Requested time steps (1 Jan 2025, 00:00–23:00)").
2. Parity test `VERDICT_WORDS` (`harness/grid_readiness_calculations.py`) against `GridReadinessScorecard.tsx`.
3. Check whether the sealed MIP disclosure ("Integer (MIP) solve …") reaches the Word export or evidence details; give it render-time wording if so.
4. Frozen /1 metric labels still carry engine words ("Rating (s_nom_opt …)", "… (generator snapshot weights)") and need /2 versions.
5. The shared "<metric>: unavailable (<reason code>)" line (`assurance.py` ~754, ~814) prints reason codes such as no_co2_cap.
6. The generator-dispatch disclosure line in `calculations.py:157` still says "snapshot weights".
7. Live E2E not run for system-cost (draft came back limited, cause not found) or store-dispatch/link-flow (3bus has none); live branch-loading and capacity E2E passed.
8. Observed lines still print raw metric and attribute names ("p_nom", "peak") and `harness/predicates.py:157-175` `line()` prints raw threshold and unit: need a display map (decide with UX 41).
   UX 41 conditions for this follow-up: (a) the map reuses the panels' field words (`plainNameOf` / `FIELD_WORDS`) with a parity test; (b) the `repr()` fallback for non-numeric values shows no Python quotes; (c) "€", not "EUR"; (d) the predicate threshold and unit go through `answer_numbers`.
