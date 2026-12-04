<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 12 Time-base fidelity view

Status: done
Model: claude-sonnet-5-5
Model tier: sonnet
Review: UX
Blocked by: 10, 11
Size: M
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Step 3. Guided: "12 days stand in for the year" with a fidelity score and the three stress cases in plain words. Expert: duration curves (288 vs 8760), error per metric, the members' traces.

## Acceptance

- [x] Shots: `.scratch/dc-template-study-chain/shots/12/` (Guided section-6 card and Expert Time base block, light and dark; loading and unavailable states in light)
- [x] Error figures are read from the backend (`GET /api/projects/{name}/time-base-fidelity`, PR A), not recomputed

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

Frontend, reusing the RP-12 compare view

## Backend gap

Found when the view was started: issues 10 and 11 merged the engine, but no route exposed the fidelity figures, the stress cases, the duration curves or the members' traces (the error figures lived only in `tests/test_linked_days_fidelity.py`). The coordinator split the work: PR A adds the read-only route `GET /api/projects/{name}/time-base-fidelity` (`services/time_base_fidelity.py`, built from `stress_bundle`); PR B is the view and turns this issue done.

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (44), plan GO for PR A, standing ruling (verbatim):

1. Include `full`, via `full_year_metrics(year)` next to `_evaluate` in stress_bundle.py. It is the same formula, one shared code path, not a copy. The full side uses each snapshot's own weighting, not a count of 1, so sub-hourly and weighted years are right (see C2).
2. The cost and storage-throughput errors are omitted from this route (they need LP solves). The response and the Guided text say the score judges the net-load metrics only, and a note names cost and storage throughput as "not evaluated in this view". File a follow-up issue for them.
3. The score is accepted as proposed: round(100 − max error_pct), floored at 0, `basis: "worst metric error"`, with the tolerance (3 %) and the band (good ≤3, fair ≤10, poor >10) shown beside it. The worst metric's id and its error % travel with the score, so a reader sees which metric set it. Put the tolerance and band edges in one place as constants; tests pin them as literals (3, 10).
4. No GK B. Add the fragment files the harness README asks for (route chat disposition, golden route surface, not-via-chat or a chat tool, as the README says for a read-only GET).

C1. No new maths beyond `full_year_metrics`. The linked side comes from the existing linked-days layout and `_evaluate`. Test: on a tiny hand BundleYear, the full, linked and error_pct figures equal a hand computation written as literals.
C2. Weights: the full side and the full duration-curve abscissa use the snapshot weightings (cumulative hours), and the linked curve uses day_weights. Both curves end at the same total hours (8760, or 8784 in a leap year). Test a 15-min year and a leap year.
C3. A metric whose full value is 0 or non-finite reads `error_pct: null` with a reason, never a division error or inf. The score is then null, with the reasons joined (never one hiding another). The band is computed from the score, never shown without it.
C4. Read-only: the route uses the same project read and ACL helper as routers/study_chain.py, takes no mutation lock, writes nothing, and does not hash the network before it knows there is a linked-days setting to judge (GK A (42) ruling 3). Test that the project files' mtimes and bytes are unchanged after a GET.
C5. Refusals: no timestamped single-period network, no linked-days setting, a multi-period or partial year. Each gets a plain-words 409/empty state naming the cause (reuse year_from_network's named refusals), with no internal keys, and a test per case.
C6. Response size: member traces and the two curves only. The full curve is 8760 points (or the year's step count), and the PR body states the payload size on the DC template.
C7. At the trial merge I run test_route_chat_disposition, test_project_route_acl_policy, test_write_surface_lock_policy, test_golden_coverage, the assistant inventory and route parity --check, and test_packaging_requirements if a new import appears. Run them yourself before you ask for review.
C8. Before the OK: mp-code-review against issue 12 (PR A scope) and scripts/coord/mutants.py on services/time_base_fidelity.py and the new helper, with survivors argued in the PR body. Required kills: the max (vs mean) in the score, the floor at 0, the weighting on the full side, and the zero-full guard.
