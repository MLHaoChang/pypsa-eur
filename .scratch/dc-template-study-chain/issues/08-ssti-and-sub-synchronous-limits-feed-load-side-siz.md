<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 08 SSTI and sub-synchronous limits feed load-side sizing

Status: done (#2995 engine, #3006 UI; follow-ups filed as issue 77)
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 07, ../../grid-compliance/issues/08d-subsync-modes-outside-band.md
Size: M
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The `gridspine/static/ssti_uif.py` and `subsync_scan.py` results give a power-oscillation limit per frequency band. The 07 filter is shaped to respect it, and a sizing-loop forward check proposes a BESS power or filter cut when it cannot. This reuses the spectrum input (`.scratch/asset-sizing-loop/issues/09`).

## Acceptance

- A load with a step frequency inside a torsional band fails before smoothing and passes after (test)
- The cut appears in the loop's history with its source

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/adequacy/sizing_loop.py`, `services/solver/load_smoothing.py`, `gridspine/static/ssti_uif.py`

## Surfaces

- Guided: One line in step 2 ("shaped to avoid shaft oscillation")
- Expert: Band table

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

**2026-12-18 audit (still open).** Missing: the sizing-loop forward check that cuts BESS power or the filter (`sizing_loop.py`, `load_smoothing.py` have no ssti/subsync references; `static/ssti_uif.py` and `subsync_scan.py` exist), the test where a step inside a torsional band fails before smoothing and passes after, and the cut recorded in the loop history with its source. No PR yet.

## Comments

GK A (63) engine plan verdict (2026-12-19), verbatim:

GK A (63): DC study-chain 08 engine plan GO, one PR, with T1–T10. Record this GO and T1–T10 verbatim under `## Comments` in the issue file before review. I'm near my hand-off, so GK A (64) may review the PR. These conditions are the contract either way.

T1 (limit formula): spell out which S is which. UIF_i = (S_plant/S_i)·(1 − SC_i/SC_tot)² (EPRI form), so ΔP_lim = eps·S_i/(1 − SC_i/SC_tot)². Check that the code's UIF matches `ssti_uif`'s existing definition term for term. Test hand values on two gensets of different ratings and SC shares, so a swapped S or a missing square changes the literal (GK A (47): distinct non-unit values). UIF 0 → no limit, tested. A 0 or NaN in SC_tot or S refuses by name, never inf.
T2 (assumed inputs): eps 0.01 pu and the 1 Hz clearance are assumed when the profile doesn't set them. Every row lists its assumed inputs. A pass that rests on an assumed eps reads "pass (assumed eps)", never a plain pass (same rule as AS11B-RVC-1 for X/R). A cut driven by an assumed eps names that too.
T3 (measure resolution): the band is evaluated only if the window's frequency resolution (1/T) is ≤ c/2 and the band's upper edge is below Nyquist. Otherwise the band is `not_evaluated` with the reason, never clear, and never a cut. Pin the amplitude normalisation of `spectrum`/`band_energy` (one-sided, window correction) with your square-wave oracle, and add a pure-sine case where the expected amplitude is exactly A (±1 %).
T4 (shaping): use a causal band-stop (`sosfilt`), not zero-phase `filtfilt`: a battery controller can't see the future, and zero-phase under-sizes the battery. If you think zero-phase is right, argue it before building. With no bands, or `torsional_shaping` false, `_target` output and the smoothing run's stored bytes equal master's, pinned by a literal or a hash computed on master (GK A (44): a default-on change that changes nothing when unused).
T5 (staleness): the new SmoothingSettings field, the torsional modes, eps and the clearance enter the smoothing run's own stamp/digest, but only when bands exist, so existing stamps don't move. Name the stamp and add a pin test.
T6 (forward check freshness): the sizing loop's `torsional` check reads the stored smoothing run only when it is fresh against the current network, settings and modes (bind its digest at read). A stale, missing or unreadable run reads `not_evaluated` with a named reason, never a pass and never a cut (GK A (60) 5; GK A (48) G4-2).
T7 (composition with other floors): state how `{"p_floor_mw": need}` combines with the existing BESS floor cuts (reserve, smoothing, ride-through) on the same battery. If shaping power and reserve headroom are needed at the same time, the requirement adds on the right-hand side; one unit of headroom never satisfies both (GK A (45) S1). If `need` already includes the smoothing slice (shaped target vs load), say so and test that it is not counted twice.
T8 (EMT flag and lever none): a subsync `flag` near the mode keeps the band but reads "EMT study needed", lever none, and never a cut or a pass. A band the shaping can't meet is lever none with its named reason. Test each, plus the exact boundary of "near" (c).
T9 (history): `cut_sources` is a new key on round rows only when a cut has a source, so existing loop histories keep master's bytes (pin). List every reader of round history and say each one tolerates the key.
T10: hand mutants on the UIF square, the S choice, the band edges (< vs ≤), the resolution gate, the causal filter, the freshness gate and the cut emission, each shown killed. Run `scripts/coord/mutants.py` on ssti_uif and load_smoothing too. Use generic engineering only (SAGC-1). Templates byte-identical: state the before/after. One release-note fragment.
