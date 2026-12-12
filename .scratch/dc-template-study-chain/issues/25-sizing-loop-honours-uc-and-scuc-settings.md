<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 25 Sizing loop honours UC and SCUC settings

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 22
Size: M
Wave: W2
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The inner solves of `run_sizing_loop` use the project's UC, SCUC (22) and the time base (10) instead of ignoring them, with a flag for a relaxed-UC speed path.

## Acceptance

- A loop run with UC on reports committed-unit results
- The relaxed path is labelled

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/adequacy/sizing_loop.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

2026-12-12, GK A (53): plan GO with conditions.

- U1 One construction: the UC keywords (MIP knobs, planning UC, island merge, linearised-modular refusal, plain relax) are built by one function that `run_simulation` and the loop's `solve_once` both call; a test pins identical solve kwargs over no committables, binary, linearised, island UC, and plain.
- U2 Restore on every exit: `relax_for_plan`'s restore runs in a finally; committable flags are byte-equal after a solve that raises (test).
- U3 `uc_inner` is a validated Literal (unknown value: 422) and is part of the loop's recorded inputs; check whether `SizingInputs` feeds a fingerprint or investment-case digest.
- U4 A relaxed verdict is never certified: with `reduce=False` and "relaxed", the verdict line says committed-unit results are linearised; no apply or hand-off reads it as binary (tests).
- U5 A MIP stopped by its gap or time limit is named on the row and the verdict where it binds; a time limit with no incumbent is a failed round.
- U6 Committed hours and start-ups use the snapshot weightings (linked-day weights count); test with non-uniform weights and a hand value.
- U7 Release note discloses that the default now commits the project's UC in the inner rounds; the PR states the DC template's solve-count and runtime deltas (MONEY-YR-SEED-1).
- U8 Revert mutants for tests (a)–(e) and U1–U6, listed in the PR body with reasons for any survivors.
- U9 No master test literal moves undisclosed; a moved one is recomputed here and its comment names the commit.
