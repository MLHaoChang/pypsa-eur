<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 40c Chain stages read their limits from the study basis

Status: ready-for-agent
Review: GK A (adequacy and grid-readiness engine) + GK B (study chain)
Blocked by: 40, and the stage runners that call `study_chain.record_stage`
Size: M
Confidentiality: SAGC-1 and GC-TEXT-1.

Issue 40 adds the one reader, `basis.limits_for(stage, basis)`, and the pin (`record_stage(criteria=...)`). No stage runner calls `record_stage` yet, so the engines still read their limits where they did before:

- smoothing: the ramp limit from the template's `connection_ramp` ledger row (`services/adequacy/grid_readiness.py` `_limit_from` → `smoothing_screen`);
- adequacy: the LOLE target from `reliability_goal.effective_goal` and the pack;
- planning: the sizing loop's goal and constraint inputs (`services/adequacy/sizing_loop_runner.py`);
- power quality: the grid-code profile limits in the grid-readiness scorecard.

## What

When each stage runner records its stage, it takes its limits from `limits_for` and pins them with `criteria=basis.STAGE_CRITERIA[stage]`, so a changed criterion marks exactly the stages that judged it out of date.

## Acceptance

- Each runner's limit is the basis value; a test overrides a criterion and watches the runner's result change.
- No runner keeps a local constant for a limit the basis holds.
- The before/after template results are stated when they move (MONEY-YR-SEED-1 pattern).

## Solver-driven criteria (GK B on #2342)

Once a basis is stored, `co2`, `cfe`, `cost_basis` and `availability` no longer follow later changes to the solver or finance settings or to the reliability goal: the stored values win. Decide whether these criteria read through to the settings until the user overrides them, or whether a settings change rewrites the stored basis.

**2026-12-18 audit (still open).** Partly started: only `pq_check.py:365` calls `basis.limits_for`. Missing: `grid_readiness._limit_from` (smoothing), `reliability_goal` (adequacy) and `sizing_loop_runner` (planning) still read limits locally; no pinning with `criteria=STAGE_CRITERIA[stage]`, no override test, local constants not removed, no before/after template results; GK B question on solver-driven criteria undecided.
