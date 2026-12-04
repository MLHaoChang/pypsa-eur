<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 45 BESS degradation and cycling into lifecycle cost

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 44
Size: S
Wave: W1
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Equivalent full cycles and depth of discharge from the dispatch result drive a degradation model. Degradation sets the capacity fade, the year the BESS is replaced, and the replacement cost in the lifecycle-cost metric (issue 44).

## Acceptance

- A fixed cycling profile gives the expected fade and replacement year (hand-computed test)
- Deeper cycling shortens life, shallower cycling lengthens it (monotonic test)
- The replacement cost reaches the lifecycle total
- Degradation parameters have a source and are shown in the ledger
- Existing replacement tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/finance/replacements.py`, `services/finance/case.py`, `solver/storage_inventory.py`

## Guided / Expert surfaces

- Guided: one line, "battery replaced in year N"
- Expert: cycles, depth of discharge and fade by year

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (44) plan GO, 2026-12-03, conditions recorded verbatim:

> C1. Cycle counting is rainflow, not consecutive turning points. Pairing adjacent extrema splits a large cycle with a small nested one into shallow half-cycles, which is optimistic under a power law with k>1. Implement the ASTM E1049 three-point rainflow in-house (no new dependency), and test it against the standard's worked example as literals.
> C2. Damage is Miner's sum per counted cycle: fade_cycle_y = EoL_fade · Σ_i n_i·(d_i/d_ref)^k / N_ref, never N(mean DoD). With k>1, d^k is convex, so a mean DoD understates damage. Report the throughput-weighted mean DoD only as a display figure. Test: two profiles with the same mean DoD and different spread; the wider one fades faster.
> C3. EFC and cycles are counted per period and scaled by the snapshot weightings (representative or linked days and sub-hourly steps included), with SoC read for both layouts via `state_of_charge`. E is the solved energy capacity (e_nom_opt, or p_nom_opt × max_hours). E ≤ 0, NaN or missing SoC gives no degradation for that asset plus a named flag, never a division error or a silent zero fade. Tests cover a weighted day (weight 30) and an hourly year that give the same EFC.
> C4. The replacement year is the first year whose cumulative fade reaches EoL_fade. The life is that whole year (never rounded up), and the binding life (stated vs degradation) is named in the report. Calendar and cycle fade are additive, as the docstring says. Years past the last template use the last template's cycling, and the report says so.
> C5. One reader: `apply` sets the energy part's lifetime, and schedule, LCOS, terminal value and lifecycle cost read only that. Test: the same case with the life hand-set to L_deg gives byte-equal finance outputs to `apply`. replacement_rule=fixed leaves the life untouched and flags `degradation_not_scheduled:<asset>`, tested.
> C6. Degradation never enters `_network_input_fingerprint` (no LP effect; GK A (41)). If a digest covers finance inputs (assumptions/investment-case), the params and their source enter it, so a cached finance result goes stale when they change. Test both.
> C7. The placeholder params are shown as assumed, with the public source (power-law DoD stress form, Xu et al. 2018, and 80 % SoH end of life). No OEM name appears anywhere. Capacity fade not feeding back into dispatch is a ledger "disclosed as ignored" row (later-year energy is optimistic), with a follow-up issue filed (GK A (42) ruling 1).
> C8. The PR body gives before/after for each template with storage (replacement year, lifecycle total) on a fixed seed (MONEY-YR-SEED-1). Hand and SAM cases with cycles=None are byte-identical to master, pinned against literals, not against the same code with a monkeypatch (GK A (32)).
> C9. Before the OK: mp-code-review against issue 45, and scripts/coord/mutants.py on degradation.py, the SoC/EFC adapter and the lifecycle hook, with survivors argued. Required kills: the k exponent, Miner summation vs mean, the weighting scale, min(stated, L_deg), the first-year-reaching comparison (≥ vs >), and the fixed-rule bypass.
>
> Tests pin literals, never the module's own constants.

Default ON for the guided (part_lifetimes) path accepted by GK A, subject to C7 and C8. Follow-up for C7: issue 57 (56 was taken by #2339).

Owner decision DC45-DEGR-ON-1 (2026-12-03, via the coordinator): degradation ON by default after the before/after table (eh_ipp_hybrid 29.33 → 12.89 M EUR post-tax NPV, named in the release note); the curve stays labelled "assumed" with its source in the ledger.

GK A ruling on #2341 (2026-12-03), on the qa_decision_study failure: the guided decision study stays degradation-free in 45. Its own basis (`mvp_basis_no_degradation`, ledger rows 14–15 `not_used_in_mvp1`, the `no_degradation` note) says degradation is not modelled, and DC45-DEGR-ON-1 covers the guided and template finance path. The curve is an explicit parameter of `build_finance_case` (default `GENERIC_LFP`); only `engine_adapter.option_case` passes None. A test pins both sides. qa_decision_study passes unchanged. Follow-up: issue 58.
