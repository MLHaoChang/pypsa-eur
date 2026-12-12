<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 23 Spinning reserve deliverability

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 22, 04
Size: M
Wave: W2
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Reserve products (fast at 10 s, spinning at 10 min) with deliverability. Unit ramp limits the delivered reserve, and BESS reserve is limited by SOC over the product's duration and by PCS headroom, applied by role (04). This extends `operating_reserve.py`.

## Acceptance

- BESS at low SOC contributes no more than SOC divided by duration (test)
- A unit's reserve is no more than its ramp × time

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/solver/operating_reserve.py`, `scuc.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (52), plan GO (2026-12-12), conditions verbatim:

Answers. Q1: (A), one `reserve_fast_share`, off by default. Q2: (A), D_fast = 10 min and D_spin = 60 min, both editable, shown as assumed defaults wherever the result states them. Q3: (A), the same η_d·soc/D_spin bound in scuc.py, so the two paths agree.

R1. Ramp cap time base. `scuc.snapshot_minutes` is one scalar (the modal step), but ramp_limit_up applies per snapshot transition. Use each snapshot's own length in the cap (r ≤ status·p_nom·ramp·T_k/Δ_t, with Δ_t from the snapshot's generator weighting in minutes), as the storage rows already use their own w(t). If you keep the shared scalar for SCUC, the reserve row still uses per-snapshot Δ_t. Test on non-uniform steps (e.g. 30 and 60 min) with distinct, non-unit ramp, T and p_nom values, so a swapped or dropped factor changes the literal (GK A (47), #2421).
R2. Units in the SOC bound. Write it as D_k[h]·r ≤ η_d·soc(t), using the end-of-step soc the module already uses (GK B F1: not soc(t−1)). Test a low-SOC case where the new bound binds below the existing step-energy and PCS bounds, at a non-unit η_d.
R3. Nesting and N-1. Write in the module docstring that fast ⊂ spinning (one MW counts in both rows), and why. Where #2369 S1 adds the N-1 requirement to the operating-reserve RHS, say how the fast row is treated: the same addition, or a documented reason it does not apply. One MW of headroom must never cover both N-1 and fast unless the docstring states that the contingency response is the fast product. Pin whichever you choose with a test.
R4. Default byte-identity. With the fast share off and no finite ramp_limit_up, the LP is byte-identical to master: same constraint names and coefficients, objective equal to a literal recorded on master, on a fixture with the reserve ON. Check it against a literal or master's function, never a monkeypatched None (GK A (32)).
R5. Fingerprint. The new SolverConfig fields (reserve_fast_share, the D and T overrides) are LP inputs, so they enter `_network_input_fingerprint` and the investment-case digest. At their defaults they must leave both digests unchanged from master, so existing stamps stay fresh. Test both directions.
R6. Result payload. Add the per-product block only when the fast product is on. With it off, `operating_reserve_result` is key-for-key master's, so evidence hashes don't move (GK A (38) L1, GK A (46)).
R7. Roles. A load-side BESS holds 0 in both products, tested. A unit whose ramp limit is NaN/inf or missing keeps today's form, tested. A ramp_limit_up of 0 gives r = 0, never an unbounded r.
R8. Template results. State before = after per template with the run evidence, as planned. List any existing-project behaviour change (finite ramp, sub-hourly snapshots where 60 min binds) in the release note.

GK A (52), R2 amendment (2026-12-12), verbatim:

R2 answer: (A), with one change. You're right that a cancelled charge uses no stored energy, so (B) is wrong. But the cancellation only lasts while the plan is charging. With sub-hourly snapshots and D_spin = 60 min, the charge planned in step t may end after w(t), and the rest of the sustained reserve must come from storage. So credit the cancelled charge for at most the step:

  D_k·r − min(D_k, w(t))·p_store(t) ≤ η_d·soc(t)     (D_k and w(t) in hours, both constants, so it stays linear)

When D_k ≤ w(t) this is exactly your (A): hourly snapshots with D_spin 60 and D_fast 10 both reduce to it, and the two existing tests stay unchanged. Add one test: 15-min snapshots, a charging battery, D_spin = 60 min, where the min(D, w) term binds below (A)'s value. Give it a literal, with η_d ≠ 1 and p_store, soc, w and D all distinct (GK A (47)). Record this R2 amendment under the issue's `## Comments` with the others, then push.
