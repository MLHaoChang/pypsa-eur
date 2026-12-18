<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 16 FMECA worksheet

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A + UX
Blocked by: 13
Size: M
Wave: W2
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Extend `fmea_sweep_runner.py` to an FMECA. Each row carries the failure mode, effect, severity, occurrence (from the RBD rates), detection and "Criticality (€ per year)" (POLISH-PW-2), plus SPOF flags from RBD cut sets and redundancy recommendations from `redundancy.py`. Export as xlsx.

## Acceptance

- Each minimal cut set of order 1 appears as a SPOF
- Criticality ranking is tested
- The workbook opens with the same rows as the UI

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/adequacy/fmea_sweep_runner.py`, `rbd.py`, the results workbook

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (45), plan GO for the engine PR, 2026-12-04, conditions verbatim:

- F1 Standby cut sets: a changeover's failure on demand matters only with the primary down. So it enters as {primary, changeover} (order 2), never as an order-1 SPOF, unless the RBD has it in series. Test both shapes.
- F2 Truncation is disclosed, never silent. The payload carries `truncated: true` and max_order whenever a set was dropped, and a component with no cut set of order ≤ max_order reads lowest order ">3", not absent. SPOF (order 1) stays exact. Ranking uses the closed-form I_B, which truncation doesn't touch; test that a truncated case ranks the same.
- F3 Common cause (DC 15, #2356): if the RBD carries common-cause groups, each group's shock is a basic event. It gets its own row (mode "common-cause shock"), and it is an order-1 cut set whenever it takes down every leg of a block. Birnbaum and q use the same chain the MC reads. If #2356 isn't on your base, refuse a network with groups by name (422), and file a follow-up. Never rank as if independent.
- F4 Criticality basis: label it in the payload and the xlsx header note as "annualised upper bound: full critical peak lost for the expected outage hours". A cross-referenced class-B sweep row keeps its own measured basis, and both are shown; never merged into one number. VoLL unset gives None, never 0 (GK B Q1).
- F5 The sweep cross-reference is attached only when that sweep record is fresh against the current network's inputs; otherwise it is marked stale and gives no number. This follows the standing ruling that "unknown" is not current.
- F6 The GET routes read through ctx_read (services/network_read.py), never a bare ctx.network: 409 network_busy during a gated write, 422 for no critical bus via the existing refusal path. The JSON and xlsx come from the one payload function, and a test checks that the rows are equal.
- F7 xlsx safety: every text cell goes through the results_workbook cell helpers. A component name starting with = + - @ is written as text, not a formula (test it).
- F8 "Existing outputs unchanged" must be shown. The results workbook gains an FMECA table, so name every pinned workbook, DC template or IC digest literal that moves (expected: none except a workbook sheet pin, if any), with the reason, in the PR body.
- F9 Basis: the detection table cites generic engineering (e.g. IEC 60812 style 1–10 ratings) or SAGC (May 2026) only. Occurrence = λ·8760 uses rbd._rates in per-hour units (assert that). The recommendation map falls back to "add a parallel path (N+1)" for an unknown role.
- F10 TDD as listed, plus mutants on fmeca.py (MOCUS minimisation, the k-of-n subset size, the Birnbaum sign, the SPOF flag and the truncation flag), with survivors killed or argued in the body.

UX (40), plan GO for the UI PR, 2026-12-04: FMEA tab as the interim home; conditions 1–9 (Guided SPOF sentences in the existing Guided FMEA home, headers in words, key line, role words, ResultState states, xlsx button, light and dark shots, vitest), carried in the UI PR body.

Follow-up (F3): `fmeca.fmeca_table(..., groups=...)` takes common-cause groups, but `build_fmeca_payload` passes none, because no project carries groups yet. When issue 59 (`template_groups`) lands, pass its groups into `build_fmeca_payload`, so each shock gets its row on the route and the xlsx.

Done: engine #2367 (GK A OK @ded568af), UI #2368. Follow-ups: 16a (FMECA in chat), and issue 59 carries the common-cause groups wiring (F3).
