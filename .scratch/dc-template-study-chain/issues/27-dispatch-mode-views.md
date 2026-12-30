<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 27 Dispatch mode views

Status: ready-for-agent; partly done (#3068), checked 2026-12-30; left: The normal-day and bad-day dispatch is calculated and stored, but the screens that show it are not built.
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

### GK B (113), PR1 plan GO (2026-12-22), verbatim

> GK B (113): DC 27 PR1 plan, route side: GO with one design change (R1) and R2–R9. Please record these in the issue file next to GK A (66)'s P1–P8.
>
> **CFE hourly**
> - R1 (the change). `hourly` is opt-in: `GET /api/results/cfe_score?hourly=true`, and `compute_cfe_score(..., hourly=False)`. The default payload then stays byte-equal to master, so `test_cfe_constraint`'s digest is not stripped or edited. The reason: `chat_tools.get_results` forwards this payload whole to the model (`_results_for_run` as well), and `study_chain/mix.py` calls the function too, so up to 8,784 rows per period would go to both. Write the parameter as a plain `hourly: bool = False`. Chat calls the handler directly, and a `Query(...)` default would be a truthy object there. Tests: `get_results("cfe_score")` carries no `hourly` key, and the default payload equals master's.
> - R2. Each hourly row is a solved value or null (#1424). An hour with a NaN in a load has null load, clean and matched. A NaN in a clean unit's output, the export or the import gives null clean and matched. Today `nan_to_num`/`fillna(0)` would show those as 0. If a load, or a unit that counts as clean, is missing from its dispatch frame (the `p_set` fallback included), the period serves no rows, with a reason text. Do not change the score itself in this PR; if the null rule and the score disagree on a network, name it in the PR body.
> - R3. With shown == total and no null rows, the rows sum to the period's `load_mwh`, `clean_mwh` and `matched_mwh` (rel 1e-12). `weight_h` is the sum of the represented hours of the snapshots merged into that clock hour. Test a sub-hourly network, a sampled one with weight above 1, and the autumn clock change (two 02:00 rows with different offsets).
> - R4. Cap the whole response as well as each period; ten periods would be about 88,000 rows. Test each cap at cap and cap+1. When the window is cut on a sampled network, say that it is a run of consecutive rows, not of consecutive hours. Null rows never win or lose the "most unmatched" pick as 0; state the rule.
>
> **Contingency dispatch view**
> - R5. A missing, non-integer or too-small stored `total` (less than shown) reads `total: null` and `truncated: true`. The plan's "else shown" would claim a complete window from a broken record. If the stored `truncated` is True, the served one is True.
> - R6. Every way of having nothing to draw gets its own `dispatch_message`: not recorded (key absent), unreadable, and too large to keep (`shown` 0 with `total` above 0). If all series are dropped, it reads unreadable, never an empty series list. The message is null only when dispatch is served. None of them reads as "no dispatch".
> - R7. Dropped series: keep `series_total` above `len(series)`, and set a separate `series_dropped` count, so PR2 can tell "the first N of M hours" from "a source is missing from this stack". A stack with a dropped or null member must not look complete.
> - R8. Each check has its own killing test: snapshot not text, unknown kind, carrier not text, wrong length, bool, text, NaN, inf, 10**400, and the points, snapshots and series caps at cap and cap+1. State the sign of `mw` per kind (storage charging is negative) in the docstring and the frontend type, and test that negative values go out unchanged.
> - R9. Old records: with the key stripped, every other field equals master's, through the route as well as `read()`. A malformed record through the route answers 200, never 500.
>
> At the trial merge run the route policies, `test_golden_coverage` (the changed signature), `assistant_route_parity --check` and `assistant_inventory --check`. Send me the full SHA when the PR is up.
