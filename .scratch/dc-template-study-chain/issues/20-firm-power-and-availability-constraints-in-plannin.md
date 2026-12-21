<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 20 Firm power and availability constraints in planning

Status: done (engine and template test merged earlier; #2904 firm k on the RAM path; #2914 results route and UI; #2917 margin-mask guard)
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 02, 03, 17
Size: M
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The firm-capacity rule (the largest-unit or N-k loss covered by the rest plus BESS for its duration) and the availability target as planning constraints. The CCGT and fuel cell take part, and CAPEX, OPEX and total cost are split per technology.

## Acceptance

- The template plan meets firm power after the largest-unit trip (test)
- The cost split adds up to the objective

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

The availability figure is the agreed metric from issue 43: import it from `services/study_chain/availability.py` (`AGREED_METRIC`, `lole_hours`, `eue_mwh` and the inverses); `tests/test_study_chain_availability.py` fails on a second definition.

`services/solver/island.py`, extendables, finance

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

**2026-12-18 audit (still open).** No PR yet. Missing: firm-capacity and availability constraints in the planning model (`island.py` has none), the per-technology CAPEX/OPEX/cost split summing to the objective, and the template test after a largest-unit trip.

## Comments

GK A (60) plan GO, 2026-12-18, on Q1 (a) in-LP Poisson-binomial k, Q2 (a) constant loss over candidate ratings, disclosed, Q3 (a) battery duration required, under conditions F1–F10 (verbatim):

- F1. One walk. firm_power builds its left-hand side from the same classification and masks as the reserve-margin row: extract a shared builder in adequacy.py, and add adequacy.py to the allowlist with that as its stated change. Only the coefficient differs: nameplate × static p_max_pu for N-k against PRM's derating d. Existing PRM tests pass unchanged, and a test pins the PRM row's coefficients with a whole-dict literal on a fixture before and after the extraction (GK A (57) 1).
- F2. StorageUnit has no e_max_pu or e_min_pu; those are Store attributes. Credit β_s = min(p_max_pu_static, max_hours·efficiency_dispatch/D) and state the "starts full" assumption in facts. Load-side BESS (bess_roles.hourly_credit False) and inflow/energy-limited units get 0 and are listed, as in the PRM walk. Hand literals: 4 h at D=2 → 1.0·p_max_pu, D=8 → 0.5·η.
- F3. Missing outage data is never q=1. With q=1 the unit counts as always out for k but is still credited on the left-hand side, and an all-missing fleet trips FLEET_ALL_OUT for the wrong reason. A unit whose resolve_outage_params source is "missing", or whose q is not in [0,1), is refused by name when the availability target is on, as PRM's unpriceable list does. With only firm_power_k it needs no q.
- F4. loss_k is per period: the k largest ratings among the units active in P (get_active_assets), never the whole-horizon candidate multiset. A 2040 vintage doesn't trip in 2030. The same goes for k from the target: the fleet is per period, and k is per period too.
- F5. Q2 (a) disclosure: facts carry, per period, the assumed loss_k, the built fleet's actual k-largest loss post-solve, and the MW of firm capacity forced by unbuilt candidates (assumed − actual, when > 0). Test a case where a large unbuilt candidate forces it, with the literal.
- F6. Both rows on (reserve_margin and firm_power): test that both constraints exist and bind independently; the facts are separate keys.
- F7. Islanded, or a period with no credited unit: refused by name, not a 0 ≥ peak infeasible solve.
- F8. Cost split: the residual row is explicit (objective constant, slack penalties); the test asserts rows + residual == n.objective to rel 1e-9, and the residual equals its hand value on the fixture, so it can't silently absorb a missing asset.
- F9. Infinite p_nom_max on an extendable with the target on is refused by name (as planned). Also a non-integer p_nom/unit on a fixed modular fleet is refused by name, never floored silently.
- F10. Mutants on firm_power.py and on the extracted shared builder. Survivors in the PR body: "reachable only under a fixture we don't have" is not equivalent (GK A (59) 2).
- The rest stands as planned (off ⇒ user_fn identity, OFF_WHEN_FALSY, strategy refusal, acceptance test, template before/after table).

- 2026-12-19: follow-up (a) in #2914: `GET /api/results/firm_power` (per-period firm-power facts from `n.meta["firm_power"]` and `firm_power.cost_split`), the Results › Summary card "Firm power after a unit trip", and the intent rows' `firm_power` facts. Plan GO from GK B (105) (C1–C8) and UX (55). No engine change.
