<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 40c Chain stages read their limits from the study basis

Status: ready-for-agent (PR1 in progress: ram and planning runners; PR2 waits on the owner's ramp-source answer)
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

The 2026-12-18 builder answer: closed by owner decision DC40B-BASIS-1 (2026-12-10, one source). The four criteria always read through to the Goal and to the solver and finance settings. An override of them is refused, and a stored copy that disagrees reads as out of date. GK A (60) and GK B (103) agreed on the PR1 plan.

## Comments

**PR1 plan (2026-12-18).** Scope: the ram and planning runners (`services/study_chain/bundle_chain.py`), `record_stage(judged=...)` with `stage_limits` (`services/study_chain/__init__.py`), and `poc_ramp` dropped from `STAGE_CRITERIA["planning"]`. Only these two stages have runners: load, dispatch and dynamics are recorded `NO_RUNNER`, and pq_check is a check record. `bess_stage4_inputs._availability_target` already reads `study_chain.study_basis`, the same single read. Stage 4 is not a chain stage, so it pins nothing (GK A (56) 1).

GK B (103) plan GO, conditions verbatim:
- Q1 (a): DC40B-BASIS-1 closes it. Q2 (a): pin only what the runner reads. Q3 goes to the coordinator as an owner question. PR2 waits on that answer and on GK A.
- C1 One read. The runners get the effective basis (stored, then with_settings, then with_grid_code) from the same function the Expert table and staleness use, not a second composition. A test asserts that the runner's limits equal limits_for over that same function's result.
- C2 Pin equals judged. The criteria pinned are exactly the keys of `judged=`, and record_stage refuses if they differ (a missing or extra criterion). Each runner's judged keys equal STAGE_CRITERIA[stage]. (The table-text part is withdrawn: no UI reads STAGE_CRITERIA.)
- C3 Freshness. The race test changes the basis through the real write path between the read and record_stage, never by patching `_basis_of`. The refusal leaves no record and no partial pin; assert the store is unchanged.
- C4 Planning cfg≠limits refusal. Say in the PR when it can fire, given that DC40B-BASIS-1 makes the two equal by construction. Give it a killing test through a real divergence. If it is unreachable, say so and keep it as a guard with a direct test.
- C5 Invalid stored basis. Use a real corrupt or invalid basis file on disk. The stage is refused by name and nothing is recorded. Test it per stage (ram, planning).
- C6 Old records. A ram or planning record written before 40c stays current after the PR. Test it with a fixture written by today's code path, not a hand-made dict.
- C7 Numbers. Show before/after for the EH datacenter template in the PR body; ram and planning outputs must be byte-equal. Run mutants on record_stage, `_ram_target`, the planning runner and bess_stage4 `_availability_target`, and list the survivors.

GK A (60) on PR1: Q1 (a) and Q2 (a) agreed (a record never claims a judgment it did not make, GK A (56) 1). The judged= re-read under the lock compares every criterion the runner read (GK A (58) 2, GK A (59) 3).

GK A (60) PR2 GO conditions if the owner picks Q3 (a), the basis as the one ramp source, verbatim in substance:
- R1. A connection_ramp ledger row whose unit is not MW/min, or whose value is not finite and > 0, is refused by name. Only an absent row falls back.
- R2. The PQ-profile fallback is labelled "assumed (PQ profile <name>): not scaled to this connection" and stays assumed. A hand case with no ledger row at two connection sizes shows the same limit and the label.
- R3. `grid_readiness.connection_ramp()` surfaces a BasisError as "the ramp limit could not be read (…)" in the scorecard row, the smoothing screen and the sizing note, never as a silent None. Only the islanded case returns None (SH41-OFFGRID-1). Test both.
- R4. A test that walks every registered template pins "every shipped EH template has a connection_ramp row". Scorecards before and after on each template whose number moves, plus one project with no ledger row.
- R5. The old sidecar inline user limit is migrated or refused by name, never dropped. Test a stored sidecar limit read after the change.
- R6. One source, pinned: a test sets the basis poc_ramp and asserts the scorecard, the smoothing screen and the compare.py sizing ramp all return that value, each route's body pinned by a literal (GK A (57) 1).
- Mutants on grid_readiness `_ramp_row`, `connection_ramp` and basis `_poc_ramp`.
