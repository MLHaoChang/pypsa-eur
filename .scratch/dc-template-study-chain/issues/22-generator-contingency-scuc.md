<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 22 Generator-contingency SCUC

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 02
Size: L
Wave: W1
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D4
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A security-constrained UC on the committable fleet, alongside the branch-only SCLOPF. For each credible generator contingency (the largest unit, the largest BESS string, the grid import), the post-contingency reserve and BESS response must cover the loss within the response time.

## Acceptance

- A test case where plain UC commits too little and SCUC commits one more unit
- The contingency list is editable
- Runtime is reported

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/solver/scuc.py`, `process_uc.py`, `operational.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (45) plan GO for PR A (engine), 2026-12-04, conditions recorded verbatim (GK A (43) ruling):

> S1 No double counting with operating reserve. When cfg has both operating reserve and SCUC on, one unit of headroom must not satisfy both. The contingency row is Σ_{j≠k} h_j(t) ≥ loss_k(t) + R_op(t), where R_op is the operating-reserve requirement at t. If that doesn't fit the code, the alternative is a refusal with both on, disclosed. Test: with both on, a case that commits one more unit than either alone.
> S2 (amended by GK A (45), option A): per-unit headroom forms live in scuc.py and mirror operating_reserve's four cases; the unbounded committable+extendable case is warned in identical wording. A parity test on the reserve tests' mixed fleet checks Σ_j h_j (SCUC) == the reserve row's LHS at the solved point, and must fail under a mutant of each of the four forms. A follow-up issue extracts a shared unit_headroom after DC 04 merges; the PR body names it.
> S3 Contingency size for an extendable element is its solved size: loss is the output variable anyway. Auto-selection of "largest by p_nom" on extendable units uses p_nom_max when finite, else p_nom. Say which in the docstring, and test a tie and an extendable case.
> S4 Ramp cap units. PyPSA ramp_limit_up is per unit of p_nom per snapshot, so the cap is status·p_nom·ramp_limit_up·(T / snapshot length in minutes), with the length taken from the actual snapshot spacing, not assumed hourly. Test (5) runs at a non-hourly resolution (e.g. 30 min) and fails under the hourly-assumption mutant.
> S5 Import loss counts only the import direction, because the RHS is eff·p and a negative p gives a slack row. Add a test where the import link is exporting and SCUC adds no binding row for it.
> S6 The battery role filter waits for DC 04: merge after DC 04 lands. The fallback (every electrical-bus battery responds) is allowed only if DC 04 is not merged when A is otherwise OK, and then it is disclosed in the PR body and gets a follow-up issue. The lost battery is excluded as its own responder.
> S7 Rolling horizon. scuc_result on n.meta must cover every window, either aggregated or as a list per window, never only the last one. Add a test through the rolling path in operational.py. Relaxed planning UC is covered by one test.
> S8 Off is identical: no variables, no constraints, the same objective, and the DC template fingerprint and IC digest literals unchanged. Add a catalogue entry, and don't edit operating_reserve.py, eh_templates.py or reliability_goal.py (#2342 stay-out). Refusals go through ValidationRefused before any build.
> S9 Confidentiality and basis: cite only SAGC (May 2026) and generic engineering for the 10-minute window. Mutants on scuc.py, with survivors killed or argued in the PR body. Send me the PR number and head SHA.
>
> S8 pins (GK A (45)): scuc_response_min defaults to None (falsy) while off, with 10 min applied only inside scuc.py; a test shows a default SolverConfig gives the same fingerprint as master. The three fields join reliability_goal.OFF_WHEN_FALSY in a one-line change after #2342 merges (ask GK A if still open); an edited list saved while off changes the fingerprint (over-reports staleness), disclosed.
>
> PR B (surfaces) goes to UX 40 plus a GK A check of the route only, opened after A merges.

DC 22 (2), 2026-12-04: PR A (#2369, engine) merged at 751d3e24. PR B (surfaces) adds the read route `GET /api/results/scuc`, the "Cover the loss of a unit" card on Results › Summary, and the three inputs in Expert Solver settings › Network › Reliability (UX 41 option 1; Guided has no home for a dispatch setting). The chat disposition of the route is held by issue 22b.
