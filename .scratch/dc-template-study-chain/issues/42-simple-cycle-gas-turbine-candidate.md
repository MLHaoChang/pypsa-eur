<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 42 Simple-cycle gas turbine candidate

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 02 (same pack files; merge after)
Size: S
Wave: W1
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A simple-cycle gas turbine (open-cycle, including aeroderivative) as a planning candidate, separate from the reciprocating gas genset and from the combined-cycle unit of issue 02. Owner decision DC-CHAIN-SCGT: "simple-cycle gas" means a gas turbine.

The defaults row and template candidate carry start time, minimum stable load, ramp, and a part-load heat rate, each with source and currency year. It uses the committable-unit machinery issue 02 adds.

## Acceptance

- The candidate appears in the template catalogue and can be picked in a plan
- Start time, minimum load, ramp and heat rate reach the LP (test reads the built network)
- A plan with the candidate commits and ramps within its limits (small dispatch test)
- Every new defaults row has a source and currency year
- The gas-genset and CCGT tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

defaults pack (`services/library/defaults_pack`), `eh_datacenter` template, `solver/fuel_curve.py`

## Guided / Expert surfaces

- Guided: listed as "gas turbine, simple cycle" among the candidate picks
- Expert: full parameter row in the catalogue

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (45) plan GO, 2026-12-04, recorded verbatim:

> GK A (45) → DC 42: plan GO under conditions G1–G10. Record them verbatim under ## Comments in 42-simple-cycle-gas-turbine-candidate.md before the PR goes up. Carrying the narrow issue-53 fix in this PR is agreed.
>
> G1 The fix fails loudly. committable_ramp.py first asserts that PyPSA's ramp rows exist for each unit it masks, under the constraint names it expects. If they are missing or renamed (a PyPSA upgrade or a fix upstream), it raises a named error, never masks nothing and adds duplicate rows. Record the PyPSA version in the module docstring and link issue 53. A test: on the issue-53 repro, after the hook, the coefficients read off the model match the committable-fixed formula with p_nom_mod and the status, and no row references another generator's p_nom.
> G2 Scope: the hook touches only units that are committable + extendable + modular with a ramp attribute set. Test that a non-modular committable unit, a plain extendable unit and the CCGT keep PyPSA's own rows unchanged (an LP diff, or a row count and coefficients).
> G3 Resolution: ramp_limit_up/down = min(1, 0.30·60·Δh) and ramp_limit_start_up = 1 − t_warm/Δh must use the actual snapshot spacing of the network being solved. Either compute them in the LP hook from n.snapshots, or recompute them on any resample. A test at 30-min resolution. Assert start_up ≥ p_min_pu, and clamp with a named warning if a resolution would break it.
> G4 First snapshot and NaN handling mirror PyPSA (up_time_before/p_init; NaN → 1), with a test for the first-snapshot row when up_time_before = 0.
> G5 Fuel curve: the two segments must be convex. Test that fuel at p_min equals p_min/η_min and fuel at full equals P/η_full, both per module and with 2 modules. The start cost applies per module start.
> G6 Basis disclosed as ledger and pack sources:
> - The min load of 20 % is the DEA central value. The DEA note says ~50 % for emissions compliance, so record it as an assumed choice with the range.
> - η_min 0.35 is assumed (DEA note B).
> - The start-cost escalation ×1.3358 is derived from technology-data's own 2015→2025 factor for this sheet.
> Public sources only (technology-data v0.14.0, DEA, SAGC May 2026); no client figures.
> G7 Off by default: with scgt_candidate None, the DC template builds and solves byte-identical to master (digest literals unchanged), and the spec dump omits the key. The pack bump to 2026-12-04 is byte-equal to 2026-12-03 apart from the 11 new rows. List every pin that moves (stamps and pack hash) and why in the body. No IC digest moves.
> G8 Paths: the hook runs through build_lp_chain on the plain solve, the sizing loop, relaxed planning UC (relax_for_plan, with continuous status) and the rolling path. One test each for relaxed and rolling.
> G9 Tests as listed (the step load commits; the start hour ≤ 0.9167·P; the start-up row binds), plus a before/after table for both DC templates with the toggle on. Mutants on committable_ramp.py: the s_{t−1} vs s_t terms, the RSU/RSD terms, the mask, the first-snapshot row and the NaN default.
> G10 File the follow-up issue for the genset sharing the OCGT cost rows, and name it in the body. Send me the PR number and head SHA.

- Status sweep 2026-12-12: Done: shipped in #2372.
