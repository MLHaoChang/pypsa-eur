<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 26 Normal and emergency co-optimisation

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 22, 23
Size: L
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A two-stage problem on shared capacities. The normal dispatch runs on the time base, and corrective dispatch runs under each contingency scenario: grid loss, largest-unit trip, fuel interruption, common-cause group from 15, each weighted by frequency. The output is lifecycle cost and availability per mode. Emergency mode is no longer only a re-solve on fixed capacities.

## Acceptance

- Capacities chosen with emergency scenarios cover each scenario's critical load (test)
- The per-mode cost split adds up
- A contingency without a feasible corrective dispatch counts expected shortfall

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/solver/contingency_dispatch.py`, `operational.py`, `island.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

**2026-12-18 audit (still open).** No PR yet. Missing: `services/solver/contingency_dispatch.py` (two-stage normal plus emergency co-optimisation), the per-mode cost split, and expected shortfall for infeasible contingencies.

## Comments

GK A (62) plan GO, 2026-12-19, for the slicing (PR1 GK A engine `services/solver/contingency_dispatch.py`; PR2 GK A wiring: SolverConfig field, solve-chain wrap, scenario builders, fingerprint test, template before/after; PR3 GK B read route) and for PR1. Conditions recorded verbatim:

> - (a) π_s = f·D/8760 expected-value weighting: agreed. It is the risk-neutral reading of "share of the year in s", and a max-over-t criterion is N-1 security, which scuc already covers.
> - (b) Copper plate in stage 2: agreed for PR1, disclosed in the docstring and in `result()` (see G6). Kirchhoff can come in a later PR if a case needs it.
>
> G1. Refusals. Add a named `ContingencyDispatchError(ValueError)` in the module, raised by name, naming the scenario and field (GK A (61) 2, GK A (57) 2). Validate everything up front:
> - f, D and voll finite and > 0 (NaN and inf refused)
> - f·D < 8760 per scenario, and Σ_s π_s < 1
> - unique scenario names
> - an outaged element exists in n and is a Generator, StorageUnit or grid_import Link; any other component is refused by name
> - critical_loads non-empty and every name in n.loads
>
> Test each.
>
> G2. Reuse what exists:
> - import links through `services/solver/adequacy._grid_imports` (eh_role == "grid_import", not a new role string)
> - voll passed in by the caller (cfg.voll in PR2), with no new default constant
> - `wrap` follows `scuc._wrap_with_scuc(network, user_fn, cfg, log_queue=None)` unless you state why not.
>
> G3. Storage energy row: d_s·D_s / efficiency_dispatch ≤ soc[u,t]. Add a hand case with η < 1. The docstring states that soc[u,t] is PyPSA's end-of-snapshot SOC.
>
> G4. Weighting: w_t is exactly the weighting PyPSA's objective uses (snapshot_weightings.objective). A multi-period network is either weighted by the investment-period objective weighting too, or refused by name in PR1. Hand cases use w ≠ 1, so a dropped weight is caught.
>
> G5. The normal stage is costed for the full year, not (1−Σπ). This keeps identity, so say it in the docstring and in result(): event hours are costed on top of normal operation.
>
> G6. Coverage is economic. result() names each scenario as covered (shed 0) or as its ES. It discloses that coverage holds only while π·Σw·voll exceeds the avoided capacity cost, that the network is copper plate, and that the elements stage 2 does not dispatch (Stores, non-import Links) are "not modelled, not credited" (GK A (56) 3). Add a hand case with low voll where the diesel is not built and ES > 0. It kills a hard-cover mutant.
>
> G7. Split: normal comes from n.statistics independently, as you planned. Each emergency_s is checked against its own hand number, not only the sum.
>
> G8. Identity: with no scenarios, the model's variable and constraint names and the objective (value, and coefficients where cheap) equal plain optimize. wrap(user_fn, []) calls user_fn exactly once with the original arguments. Use a spy that records what it received, never a stub that ignores its arguments (GK A (61) 1).
>
> G9. Mutants: run mutants.py on the module, and hand-mutate each validation guard and each coefficient (π, D, η, w, the voll term). The PR body lists every survivor with a killing test or an equivalence argument. "Reachable only under a fixture we don't have" is not equivalent (GK A (59) 2).
>
> G10. Size: the docstring states the stage-2 variable count (scenarios × (gens + storage units + imports) × snapshots). PR2 bounds it: it refuses above a named cap, or aggregates, with a test.
>
> G11. One rule decides what is out: the scenario's `outaged` set. `kind` is a label only, so grid_loss does not zero imports on its own. PR2's builders fill the set. Test that a grid_loss scenario that does not name an import keeps it.
>
> PR2 reminders (no GO yet, send its plan):
> - The new SolverConfig field is inert when off and enters `_network_input_fingerprint` and the IC digest only when set, appended so existing digests stay byte-identical, with a pin test.
> - schemas.py waits for #2917.
> - The persisted result carries G6's disclosures.

DC 26 PR1 (session_01G7qCujFgDt9CWREaRYZJjP): engine module `services/solver/contingency_dispatch.py` and its hand-case tests; not yet wired into the solve path.
