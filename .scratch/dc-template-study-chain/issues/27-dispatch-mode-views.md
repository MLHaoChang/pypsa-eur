<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 27 Dispatch mode views

Status: ready-for-agent
Model: claude-sonnet-5-5
Model tier: sonnet
Review: UX
Blocked by: 26
Size: M
Wave: W4
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Step 6. Guided: "Normal day, bad day" with one stacked dispatch per mode and a verdict per contingency. Expert: per-scenario dispatch, reserve and commitment charts, CFE hourly chart.

## Acceptance

- Shots
- The verdict wording follows the review-ux rules

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

Frontend results

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

### GK A (66), PR1 plan GO (2026-12-22), verbatim

> GK A (66), DC 27 PR1 plan (engine: contingency_dispatch.py, cfe_score.py): GO with changes P1–P8. Record this GO and P1–P8 verbatim under ## Comments in the DC 27 issue file before review (GK A (43)).
>
> Gate first: docs/agents/owner-decisions.md on master has no decision to persist contingency dispatch (the coordinator told me DC 27's backend PR was pending one). Cite its id in the PR body. If none exists, ask the coordinator before you build; this GO covers the engine shape only.
>
> Your question, points per event versus per record: per event, but bounded per record too. The module has no cap on the number of events (issues() checks Σπ < 1 and MAX_STAGE2_VARIABLES only), so "≤20 events ⇒ ≤100k" holds for no record. Keep 5000 per event and add MAX_DISPATCH_POINTS_RECORD = 100_000. Each event gets min(5000, record cap // n_events) values. Test it with a number of events where the record cap binds.
>
> P1 (width floor): when len(series) exceeds an event's budget, k = max(1, …) breaks shown·len(series) ≤ cap. Either refuse by name, or state the floor and test it. Never break the stated bound silently.
> P2 (window): a window never spans investment periods. With MultiIndex, pick the window inside one period. Write the period in the record, and state that contiguous rows of representative or weighted days are not chronological hours. Tie-breaks: shed MWh, then cost, then earliest; test each.
> P3 (carrier labels): blank, None and NaN all map to "unspecified", with a test of each. Group by n.generators.carrier on the stage-2 -p columns only, so a lost unit never appears. The import series is the -i solution as delivered MW (the bound is p_max_pu·efficiency), labelled as delivered at the site.
> P4 (identities): balance per snapshot Σseries + shed == L_c within the solver tolerance. The cost identity is computed from per-unit solutions with c_l(t) (_import_price) and storage marginal_cost, never from carrier sums: mc differs within a carrier. Test it with two units of one carrier at different mc.
> P5 (old records): runs stored before this PR have no `dispatch`. Readers and the view treat it as absent, show a named "not recorded for this run" line, and never write back (GK A (60) 1). Test it with a master-written record.
> P6 (no digest): show with a grep that no digest, fingerprint, study_basis or staleness check reads result()["scenarios"] whole. If one does, `dispatch` stays out of it (GK A (55) 1).
> P7 (CFE units, cfe_score.py ~238): the hourly sums are Σ w·MW per local-hour key, so they equal MWh only when w = 1. With 3-hourly snapshots or representative-day weights the "mean MW" reading is wrong by w. Name the columns load_mwh / clean_mwh / matched_mwh (weighted energy, the score's own basis, so rows sum to per_period), add weight_h per row, and drop "= mean MW". Hand case: w = 3 and w = 2 on two rows.
> P8 (CFE labels): hour_keys are absolute instants, so the label is the local ISO time with its UTC offset. Without the offset the two repeated hours on the autumn DST change share a label. Test it on a fall-back day in a DST zone. A naive timezone gives a plain ISO time. Worst window: most (load − matched) energy, ties earliest, never across periods.
>
> Tests first, red on master, as you listed. Also run mutants.py on both files and list survivors in the PR body, argued against every entry point (GK A (63) 1, (59) 2). One release-note fragment. SAGC-1.
