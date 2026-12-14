<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 17 Availability exchange with planning and dispatch

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 13, 01
Size: M
Wave: W2
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

RAM results become `constraints_out` (section 2.4): firm-capacity floor, block derates, availability target as a check with a lever. This extends `adequacy/coupling.py` and `frontier.py` so the planning LP and dispatch read the same numbers.

## Acceptance

- Raising the availability target raises the firm floor and the solved capacity (test)
- A derate reaches dispatch `p_max_pu`
- Every exchanged number cites its RAM run

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

The availability figure is the agreed metric from issue 43: import it from `services/study_chain/availability.py` (`AGREED_METRIC`, `lole_hours`, `eue_mwh` and the inverses); `tests/test_study_chain_availability.py` fails on a second definition.

`services/adequacy/coupling.py`, `frontier.py`, `services/study_chain/record.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (53) plan GO, 2026-12-12, with rulings:

- (a) The PRM mapping ships. It is doubly conservative (a derated left-hand side against an N-k nameplate floor). A basis line says so and points to issue 20; nothing claims it is the firm-capacity rule.
- (b) The margin is m = max over periods of (top-k MW / peak_P), never a critical-peak conversion. A test covers a period whose peak is below the critical peak. The result discloses that it is conservative in periods with a higher peak.
- (c) `apply_derates` is tested through a small dispatch LP. Wiring into the product's dispatch is left to 22/26, and nothing claims the derate reaches it until then.
- R1: an exact Poisson-binomial, with k pinned to a hand-computed literal. Missing q = 1. A fleet with every unit counted out gives a "floor exceeds fleet" row naming the cause.
- R2: applying derates twice never compounds. They are taken from a recorded base, work on the caller's copy, and refuse an unknown target.
- R3: RAM rows apply only to a fresh record. A stale or unknown record applies none, and the payload says which state it found.
- R4: the RAM run id and applied rows go into the planning inputs. Applying a floor moves the digests; an empty RAM record leaves them byte-equal.
- R5: the margin is never loosened.
- R6: one availability metric (`AGREED_METRIC`), pinned by a test.
- R7: stored records stay byte-equal. The FIRM_FLOOR direction is validated. CUT_DIRECTIONS is untouched.
- R8: `block_derates` is pinned to a hand-checked literal. Missing data is never 1.0.
- R9: built on #2671 (merged).
- R10: revert mutants and template before/after numbers in the PR body.
