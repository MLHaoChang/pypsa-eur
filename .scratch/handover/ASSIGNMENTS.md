# Codex assignments

Written by `tools/assignments.py` from `data/assignments.json`. Don't edit by hand. Where each one stands on GitHub: `tools/resume.py`.

## CODEX-A (`gridspine-pilot-root`)

In work: 4. Waiting in the queue: 11.

| Assignment | Package | Task | State | Next step |
|---|---|---|---|---|
| CX-001-r1 | The scenario table, part 1 | 105 | IN_DEVELOPMENT | CODEX-A: build, then draft PR and HANDOFF |
| CX-002-r1 | How many runs at once, part 1 | 106 | IN_DEVELOPMENT | CODEX-A: build, then draft PR and HANDOFF |
| CX-003-r1 | The three ways to plan years in one place, with a test of every engine | 93 | IN_DEVELOPMENT | CODEX-A: build, then draft PR and HANDOFF |
| CX-004-r1 | Measure a run's memory; side by side gives the same figures | 104 | IN_DEVELOPMENT | CODEX-A: build, then draft PR and HANDOFF |
| CX-012-r1 | What "calculate all" starts, skips and shows once | 107 | RESERVED_CODEX | CODEX-A: check, then ACK or BLOCKED |
| CX-013-r1 | Which stages a scenario can take from its parent | 108 | RESERVED_CODEX | CODEX-A: check, then ACK or BLOCKED |
| CX-015-r1 | One design for several futures as one model: prototype and note | 112 | RESERVED_CODEX | CODEX-A: check, then ACK or BLOCKED |
| CX-021-r1 | growth between the years, and which years of a stage must be judged | 33 | RESERVED_CODEX | CODEX-A: check, then ACK or BLOCKED |
| CX-023-r1 | groups of loads, switched off in an order, with a limit for each break | 88 | RESERVED_CODEX | CODEX-A: check, then ACK or BLOCKED |
| CX-020-r1 | a poor year's yield (P90) and the debt it carries | 91 | RESERVED_CODEX | CODEX-A: check, then ACK or BLOCKED |
| CX-022-r1 | keep, overhaul, convert, replace or retire an existing unit: years and cost | 34 | RESERVED_CODEX | CODEX-A: check, then ACK or BLOCKED |
| CX-027-r1 | seven expansion years and 100 MW: what stops, what works (the one package with real solves) | 27 | RESERVED_CODEX | CODEX-A: check, then ACK or BLOCKED |
| CX-024-r1 | an electrolyser with smallest load, standby, part load and stack change | 90 | RESERVED_CODEX | CODEX-A: check, then ACK or BLOCKED |
| CX-025-r1 | the site's area as a soft limit in the least-cost calculation | 40 | RESERVED_CODEX | CODEX-A: check, then ACK or BLOCKED |
| CX-028-r1 | steam in tonnes per hour, energy and let-down between two pressures | 70 | RESERVED_CODEX | CODEX-A: check, then ACK or BLOCKED |

## CODEX-B (`gridspine-codex-b`)

In work: 0. Waiting in the queue: 2.

| Assignment | Package | Task | State | Next step |
|---|---|---|---|---|
| CX-040-r1 | Series views for charts: fewer points with the peaks kept, average day, week, duration curve | 47 | RESERVED_CODEX | CODEX-B: check, then ACK or BLOCKED |
| CX-041-r1 | Scenario table in the browser: reading a typed cell, filling a row, pasting a block | 110 | RESERVED_CODEX | CODEX-B: check, then ACK or BLOCKED |

## CODEX-C (`gridspine-codex-c`)

In work: 0. Waiting in the queue: 4.

| Assignment | Package | Task | State | Next step |
|---|---|---|---|---|
| CX-011-r1 | Kinds of findings and the confirmation rule | 102 | RESERVED_CODEX | CODEX-C: check, then ACK or BLOCKED |
| CX-014-r1 | Compare any number of results, with differences to the base | 109 | RESERVED_CODEX | CODEX-C: check, then ACK or BLOCKED |
| CX-010-r1 | Engine checks as items of the one list | 101 | RESERVED_CODEX | CODEX-C: check, then ACK or BLOCKED |
| CX-026-r1 | does the exported grid file hold the design it says it holds? | 59 | RESERVED_CODEX | CODEX-C: check, then ACK or BLOCKED |

## Details

### CX-001-r1: The scenario table, part 1 ([offer](https://github.com/MLHaoChang/gridspine-private/issues/1#issuecomment-8248856656))

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/105-*.md` (part "PR 1") and `.scratch/integrated-tool-2026-12-31/scenarios-together.md`, both on branch `claude/merge-batches-list`
- **Accepted when:**
  - Twenty columns, each differing in any input, hold only the differences.
  - A column resolves to the same values as the same change made by hand on a copy of the inputs (test with one template, without solving).
  - A percent on a parent that is itself a percent of the base is applied once per level, never twice.
  - Unknown input, value out of range, change of a value the parent doesn't have, a loop in the tree, two rows for the same value (unit and kind of unit): each has its own clear message; nothing is dropped silently.
  - A stored bundle of today becomes a table and comes back unchanged.
  - Order of columns and rows is stable, and the table goes to plain JSON and back without a change.
- **Allowed files:** `pypsa-gui/backend/services/scenario_table/**`, `pypsa-gui/backend/tests/test_scenario_table.py`, `doc/release-notes.d/codex-cx-001-scenario-table.md`
- **Not allowed:** everything else. In particular don't change `services/study_chain/bundle.py`, `services/shapes/**` (#3607, #3608, #3613), `routers/**`, `harness/**`, `frontend/**`.
- **Branch and base:** `codex/cx-001-scenario-table` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the points above; the mutants "percent applied twice", "delete keeps a child", "a kind-of-unit row wins over the unit's own row". Commands: `VALIDATION.md`.
- **Reviewers outside Codex:** GK app, second pass. Your own internal review before that.

### CX-002-r1: How many runs at once, part 1 ([offer](https://github.com/MLHaoChang/gridspine-private/issues/1#issuecomment-8248856859))

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/106-*.md` (part "PR 1") and section 2 of `.scratch/integrated-tool-2026-12-31/scenarios-together.md`, both on branch `claude/merge-batches-list`
- **Accepted when:**
  - Same readings, same answer; no clock, no global state in the function.
  - Never a number below 0 or above the limit; no division by zero; odd readings (negative, NaN, huge) are refused or treated as missing, with a reason.
  - More runs under way than now allowed: the answer is "start none", never "stop one".
  - The table in `scenarios-together.md`, section 2, comes out of the function (16, 32, 64 GB; 1 and 6 GB a run; 4 GB reserve; cores not limiting).
- **Allowed files:** `pypsa-gui/backend/services/run_slots.py`, `pypsa-gui/backend/tests/test_run_slots.py`, `doc/release-notes.d/codex-cx-002-run-slots.md`
- **Not allowed:** everything else. In particular `services/solve_queue.py` has several open pull requests; part 2 connects this function to it later. No change of dependencies (`pixi.toml`, lock files, requirements).
- **Branch and base:** `codex/cx-002-run-slots` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; each limit alone and the smallest of them; no reading at all; the container case with sample files; the mutants "ignore the reserve", "ignore runs under way", "limit not applied".
- **Reviewers outside Codex:** GK app, GK A2, second pass. Your own internal review before that.

### CX-003-r1: The three ways to plan years in one place, with a test of every engine ([offer](https://github.com/MLHaoChang/gridspine-private/issues/1#issuecomment-8249064222))

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/93-*.md` and `.scratch/integrated-tool-2026-12-31/solve-years.md`, on `claude/merge-batches-list`
- **Accepted when:**
  - the section "Done when" of the specification. One place knows the three ways to plan several years; every row of solve-years.md has a test that runs the engine's own entry point; rows marked "silent" are strict expected failures with their task number; the CO2 and investment limits per year are compared stage by stage against all years together.
- **Allowed files:** `pypsa-gui/backend/services/solver/planning_way.py`, `pypsa-gui/backend/tests/test_planning_way_matrix.py`, `doc/release-notes.d/codex-cx-003-planning-way.md`
- **Not allowed:** everything else, above all `validation_service.py`, `schemas.py`, the loops and `services/solver/myopic.py`.
- **Branch and base:** `codex/cx-003-planning-way` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** the matrix; mutants "two ways swapped" and "a refusing row marked as working". Figures only with the pinned solver (VALIDATION.md).
- **Reviewers outside Codex:** GK A2, second pass (called by the coordinator)

### CX-004-r1: Measure a run's memory; side by side gives the same figures ([offer](https://github.com/MLHaoChang/gridspine-private/issues/1#issuecomment-8249064427))

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/104-*.md` and section 2 of `scenarios-together.md` beside it, on `claude/merge-batches-list`
- **Accepted when:**
  - "Done when" of the specification. Peak memory, build time and solver time per template for a week and, where the machine allows it, a full year, one and several stages, 1, 2 and 4 threads. Four small projects through the queue at 1 and at 4 give the same sizes, cost and missed load.
- **Allowed files:** `pypsa-gui/backend/tests/test_side_by_side_same_figures.py`, `pypsa-gui/backend/smoke/memory_per_run.py`, `.scratch/integrated-tool-2026-12-31/research/memory-per-run.md`
- **Not allowed:** everything else, above all `services/solve_queue.py`.
- **Branch and base:** `codex/cx-004-run-memory` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** the side-by-side test in the long-run lane; mutant: two jobs share one setting
- **Reviewers outside Codex:** GK A2, GK app, second pass (called by the coordinator)

### CX-011-r1: Kinds of findings and the confirmation rule

- **Team:** CODEX-C, session `gridspine-codex-c`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/102-*.md`, on branch `claude/merge-batches-list`
- **Accepted when:**
  - A test collects every code given to `_warn(` in `services/**`, and every `("warning", "<code>"` tuple (the form `services/solver/fixed_sizes.py:146` uses for errors), and fails for one without a kind.
  - An unusual value that appears after the user looked (not in `seen_hashes`) stops the start and is in `newly_appeared`.
  - Assumed values never stop a start, whatever their number.
  - Two items that differ in the value only have different hashes, so a changed value is asked again.
  - Pure: no file written, no database, no network object.
- **Allowed files:** `pypsa-gui/backend/services/finding_kinds.py`, `pypsa-gui/backend/tests/test_finding_kinds.py`, `doc/release-notes.d/codex-cx-011-finding-kinds.md`
- **Not allowed:** everything else. Above all `services/flow_service.py`, `services/flow_sections.py`, `services/validation_service.py`, every start route.
- **Branch and base:** `codex/cx-011-finding-kinds` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the points above. Mutants: "any hash accepted", "unknown warning code counts as assumed", "an acknowledged item is asked again". Commands: `VALIDATION.md`.
- **Reviewers outside Codex:** GK app, GK A2 (reads the table of kinds), second pass. Security reads it when task 102 connects it, not now.

### CX-014-r1: Compare any number of results, with differences to the base

- **Team:** CODEX-C, session `gridspine-codex-c`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/109-*.md` (PR 1), on branch `claude/merge-batches-list`
- **Accepted when:**
  - 20 columns of 300 rows in well under a second (the test allows 2 s).
  - A figure checked by hand in the test: base 1,250.0 k€ and scenario 1,100.0 k€ give -150.0 and -12.0 %.
  - Units differ (MW against kW): no difference and a clear word; nothing is converted.
  - An out-of-date column never shows a difference; `only_differing` never hides a row where some column has no value.
  - NaN and infinity in the input are refused with the row's key.
  - Same input in another column order gives the same cells.
- **Allowed files:** `pypsa-gui/backend/services/compare/many.py`, `pypsa-gui/backend/tests/test_compare_many.py`, `doc/release-notes.d/codex-cx-014-compare-many.md`
- **Not allowed:** everything else. Above all `routers/compare.py` (25 open PRs), the other files of `services/compare/`, `services/excel_workbook.py`, `services/study/report_xlsx.py`.
- **Branch and base:** `codex/cx-014-compare-many` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the points above; three columns with known differences, one out of date, one with other hours. Mutants: "difference to the neighbour instead of the base", "missing value counts as 0", "percent of the scenario instead of the base". Commands: `VALIDATION.md`.
- **Reviewers outside Codex:** GK app, second pass, finance for the money rules.

### CX-012-r1: What "calculate all" starts, skips and shows once

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/107-*.md` and `scenarios-together.md`, on branch `claude/merge-batches-list`
- **Accepted when:**
  - One scenario with a blocking item never stops the others; a blocked parent doesn't stop its children (each is a project of its own).
  - Nothing starts twice: a scenario that is calculating is in `already_running`, never in `start`.
  - With unconfirmed unusual values nothing starts; the same call with their hashes in `confirmed` starts.
  - A figure checked by hand: runs of 10, 8, 6, 4 and 2 minutes with 2 at once give 16 minutes (10+4+2 and 8+6); with 3 at once 10 minutes (10, 8+2, 6+4).
  - The same scenarios in another order give the same plan.
- **Allowed files:** `pypsa-gui/backend/services/scenario_runs/__init__.py`, `pypsa-gui/backend/services/scenario_runs/plan.py`, `pypsa-gui/backend/tests/test_scenario_runs_plan.py`, `doc/release-notes.d/codex-cx-012-scenario-runs-plan.md`
- **Not allowed:** everything else. Above all `services/solve_queue.py`, `services/study_chain/bundle*.py`, `services/scenario_table/**` (CX-001), `services/run_slots.py` (CX-002), `services/finding_kinds.py` (CX-011), `services/flow_service.py`.
- **Branch and base:** `codex/cx-012-scenario-runs-plan` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the points above; a tree of three levels; a loop in the tree is refused. Mutants: "a blocked scenario empties `start`", "up to date is started again", "the estimate sums all runs". Commands: `VALIDATION.md`.
- **Reviewers outside Codex:** GK app, second pass.

### CX-013-r1: Which stages a scenario can take from its parent

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/108-*.md` and section 3 of `scenarios-together.md`, on branch `claude/merge-batches-list`
- **Accepted when:**
  - Changing an input that a stage pins makes that stage and everything downstream not taken; a stage that doesn't read it stays taken. Shown for both groups.
  - A test over every kind of pin (each ledger row, the network fingerprint, each file, each pin, each solve rule): change one, and at least the stages that pinned it are not taken.
  - A record written before a pin existed (the field is missing) is never taken.
  - The parent's records are unchanged after the call (compare deep copies).
  - In the PR text, a list: for each stage of both groups, which inputs it pins today, and every input of the calculation you found that NO stage pins. This list is the main hand-over for our part 2; a gap is reported, never fixed here.
- **Allowed files:** `pypsa-gui/backend/services/stage_reuse.py`, `pypsa-gui/backend/tests/test_stage_reuse.py`, `doc/release-notes.d/codex-cx-013-stage-reuse.md`
- **Not allowed:** everything else. Above all `services/study_chain/**`, `services/integrated_design/**`, `harness/guards.py`.
- **Branch and base:** `codex/cx-013-stage-reuse` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the points above. Mutants: "upstream not required", "a missing pin counts as equal", "a failed parent stage is taken". Commands: `VALIDATION.md`.
- **Reviewers outside Codex:** GK A2, second pass; GK GridSpine reads the list for the grid stages.

### CX-010-r1: Engine checks as items of the one list

- **Team:** CODEX-C, session `gridspine-codex-c`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/101-*.md` (PR 1) and the last table of `solve-years.md`, on branch `claude/merge-batches-list`
- **Accepted when:**
  - For each engine the texts equal the engine's own, word for word (the test calls both).
  - A busy or failed check is "could not check", never "no findings".
  - No network is copied or solved, no file is written, and importing the module starts nothing.
  - An engine's items never carry another engine's `run_kind`.
- **Allowed files:** `pypsa-gui/backend/services/flow_engine_checks.py`, `pypsa-gui/backend/tests/test_flow_engine_checks.py`, `doc/release-notes.d/codex-cx-010-engine-checks.md`
- **Not allowed:** everything else. Above all `services/flow_service.py`, `services/run_separability.py`, `routers/**`, the loop runners and `services/integrated_design/**`: read and call them, don't change them.
- **Branch and base:** `codex/cx-010-engine-checks` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first. `design_items` with hand-made dicts (blocking, not blocking, `more`, no `where`); the sizing loop and the island with small config objects; one test through `can_run` on a saved project from the fixtures of the existing integrated-design tests (name the fixture you used). Mutants: "busy returns an empty list", "a non-blocking reason becomes blocking", "sizing items tagged as design". Commands: `VALIDATION.md`.
- **Reviewers outside Codex:** GK app, GK A2, second pass.

### CX-015-r1: One design for several futures as one model: prototype and note

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/112-*.md` and section 4 of `scenarios-together.md`, on branch `claude/merge-batches-list`
- **Accepted when:**
  - From a clean checkout with the pinned solver the script gives the same table twice, on one data-centre template and one other.
  - With ONE future the one-model result equals the separate run (sizes and cost within the solver's tolerance): the check that the prototype is built right (`--check`).
  - A figure checked by hand in the note: for one small case, the objective of the common model equals the investment plus the weighted sum of the running cost in each future.
  - Every statement about what PyPSA can or can't do names the version and the case that showed it.
- **Allowed files:** `pypsa-gui/backend/smoke/one_model_futures.py`, `.scratch/integrated-tool-2026-12-31/research/one-model-for-several-futures.md`
- **Not allowed:** everything else. No product code at all: nothing under `services/`, `routers/`, `models/`, `frontend/`.
- **Branch and base:** `codex/cx-015-one-model-futures` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** none in the product; the two checks above are in the script and their output is in the HANDOFF. No mutants.
- **Reviewers outside Codex:** GK A2, second pass, finance for the cost comparison.

### CX-040-r1: Series views for charts: fewer points with the peaks kept, average day, week, duration curve

- **Team:** CODEX-B, session `gridspine-codex-b`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/47-*.md` and the section "Time series" of `.scratch/one-template-2026-12-30/design-rules.md`, on branch `claude/merge-batches-list`
- **Accepted when:**
  - The highest and the lowest value of the series are in the reduced data, at the bucket that holds them, for every `maxPoints` from 2 to the length.
  - Reduction keeps energy: the sum of `mean` times the bucket's hours equals `totals.energy` within 1e-9 relative.
  - A figure checked by hand in the test: values 1, 3, 5, 7 with hours 1, 1, 2, 4 give energy 42, mean 5.25, and a duration curve whose value at 50 % of the time is 7.
  - 8,760 points reduced to 500 in under 20 ms on average over 20 runs (the test allows 200 ms).
  - A null is never turned into 0: a bucket of nulls is null; a mixed bucket uses the numbers and nothing else.
  - The input arrays are not changed.
- **Allowed files:** `pypsa-gui/frontend/src/utils/seriesViews.ts`, `pypsa-gui/frontend/src/utils/seriesViews.test.ts`, `doc/release-notes.d/codex-cx-040-series-views.md`
- **Not allowed:** everything else. No component, no page, no style: nothing under `components/`, `pages/`, `layout/`, and none of `package.json`, `index.css`, `api/types.ts`, `routes.tsx`. Don't change `pages/results/DurationCurve.tsx` or `utils/numeric.ts`; read them.
- **Branch and base:** `codex/cx-040-series-views` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the points above; hourly, 15-minute, weekly and monthly steps; an empty series; one point; a series with a year change. Mutants: "every n-th point instead of min and max", "mean without weights", "duration curve by number of steps". Commands: `VALIDATION.md` (front end: one file with `npx vitest run src/utils/seriesViews.test.ts`, then `npx tsc --noEmit` if the machine allows, about 1 minute).
- **Reviewers outside Codex:** GK app, second pass.

### CX-041-r1: Scenario table in the browser: reading a typed cell, filling a row, pasting a block

- **Team:** CODEX-B, session `gridspine-codex-b`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/110-*.md` (PR 1) and `issues/105-*.md` for the meaning of a cell, on branch `claude/merge-batches-list`
- **Accepted when:**
  - Every rule above has a test with the exact message; no input throws.
  - Round trip `formatCell` and `parseCell` for 1,000 generated cells (a small generator of your own in the test; no new package).
  - A figure checked by hand: parent 250, cell "-20 %" resolves to 200; on top of that "+10 %" resolves to 220, not 225.
  - A pasted cell that starts with "=", "+", "-" or "@" and isn't a number goes through the existing guards and is never evaluated.
  - Nothing here calls the network or reads the store.
- **Allowed files:** `pypsa-gui/frontend/src/utils/scenarioCells.ts`, `pypsa-gui/frontend/src/utils/scenarioCells.test.ts`, `doc/release-notes.d/codex-cx-041-scenario-cells.md`
- **Not allowed:** everything else. No component, no page, no style, no store, no API call: nothing under `components/`, `pages/`, `store/`, `api/`, and none of `package.json`, `index.css`, `routes.tsx`. Don't change `utils/clipboardTsv.ts`, `utils/coerce.ts`, `utils/scenarioType.ts`; call them. `pypsa-gui/backend/services/scenario_table/**` belongs to CX-001 (CODEX-A).
- **Branch and base:** `codex/cx-041-scenario-cells` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the points above. Mutants: "20 % without a sign accepted", "decimal comma read as a point", "percent applied to the base instead of the parent". Commands: `VALIDATION.md` (one file: `npx vitest run src/utils/scenarioCells.test.ts`).
- **Reviewers outside Codex:** GK app, second pass; Security reads the paste path.

### CX-026-r1: does the exported grid file hold the design it says it holds?

- **Team:** CODEX-C, session `gridspine-codex-c`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/59-*.md` on branch `claude/merge-batches-list` (the background; this offer is complete and holds where they differ)
- **Accepted when:**
  - a net with the kinds above written by `write_raw` in versions 33, 35 and 36 and by `write_dgs` gives no finding; each kind of finding is caused by one edit of the net **after** the expected list was made, for both formats (`other_bus` in RAW reads as one missing and one not expected); the order of rows changes nothing; the module opens nothing, the caller reads.
- **Allowed files:** `gridspine/readback/case_equipment.py`, `tests/gridspine/test_case_equipment.py`, `doc/release-notes.d/codex-cx-026-case-equipment.md`
- **Not allowed:** everything else, above all what many share: `models/schemas.py`, `frontend/src/api/**`, `alembic/**`, route and tool inventories, `harness/catalogue*`, lock files. In particular `gridspine/handoff/**` and `gridspine/ingest/**`.
- **Branch and base:** `codex/cx-026-case-equipment` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the acceptance criteria. Mutants: "extra units ignored", "power compared without the status", "`scale0` ignored", "empty list counts as ok", "nearest rating hides a missing unit".
- **Reviewers outside Codex:** GK GridSpine, second pass, Security (reads uploaded files). Your own internal review before that.

### CX-021-r1: growth between the years, and which years of a stage must be judged

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/33-*.md` on branch `claude/merge-batches-list` (the background; this offer is complete and holds where they differ)
- **Accepted when:**
  - the examples; a random test with a fixed seed: for 200 small cases a simple supply check (sum of supply below load) fails in some year of the stage exactly when it fails in some judged year; one start value with a rate behind it gives the same factors as `load_growth` to its six decimals.
- **Allowed files:** `pypsa-gui/backend/services/growth_between_years.py`, `pypsa-gui/backend/services/hardest_years.py`, `pypsa-gui/backend/tests/test_growth_between_years.py`, `pypsa-gui/backend/tests/test_hardest_years.py`, `doc/release-notes.d/codex-cx-021-hardest-year.md`
- **Not allowed:** everything else, above all what many share: `models/schemas.py`, `frontend/src/api/**`, `alembic/**`, route and tool inventories, `harness/catalogue*`, lock files.
- **Branch and base:** `codex/cx-021-hardest-year` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the acceptance criteria. Mutants: "covers when harder in one quantity", "the jump one year too early", "end year included in the stage", "`either_way` ignored", "compound rate read as straight line".
- **Reviewers outside Codex:** GK A2, second pass. Your own internal review before that.

### CX-023-r1: groups of loads, switched off in an order, with a limit for each break

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/88-*.md` on branch `claude/merge-batches-list` (the background; this offer is complete and holds where they differ)
- **Accepted when:**
  - in every hour the sum over the groups equals the shortage plus `cut_but_not_missing`; no group is short while one before it still has load; the order of the input list changes nothing; 8,760 hours x 10 groups x 20 draws (an array with a leading axis) in one call without a loop over hours in `share`.
- **Allowed files:** `pypsa-gui/backend/services/load_group_order.py`, `pypsa-gui/backend/tests/test_load_group_order.py`, `doc/release-notes.d/codex-cx-023-load-group-order.md`
- **Not allowed:** everything else, above all what many share: `models/schemas.py`, `frontend/src/api/**`, `alembic/**`, route and tool inventories, `harness/catalogue*`, lock files.
- **Branch and base:** `codex/cx-023-load-group-order` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the acceptance criteria. Mutants: "place 1 is switched off last", "break counted across a period boundary", "limit compared with >= instead of >", "UPS sized on the sum of the single peaks", "blocks rounded down".
- **Reviewers outside Codex:** GK A2, GK GridSpine, second pass. Your own internal review before that.

### CX-020-r1: a poor year's yield (P90) and the debt it carries

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/91-*.md` on branch `claude/merge-batches-list` (the background; this offer is complete and holds where they differ)
- **Accepted when:**
  - the three examples to 1e-6 relative; with yield factor 1 the debt equals `build_debt` bit for bit; revenue that does not depend on production never moves; the inputs are not mutated.
- **Allowed files:** `pypsa-gui/backend/services/lender_yield.py`, `pypsa-gui/backend/tests/test_lender_yield.py`, `doc/release-notes.d/codex-cx-020-lender-yield.md`
- **Not allowed:** everything else, above all what many share: `models/schemas.py`, `frontend/src/api/**`, `alembic/**`, route and tool inventories, `harness/catalogue*`, lock files.
- **Branch and base:** `codex/cx-020-lender-yield` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** the above, each refusal, and as mutants: "systematic part divided by the years too", "spreads added instead of root of squares", "fixed costs scaled with the yield", "largest instead of smallest debt", "z of the wrong side".
- **Reviewers outside Codex:** Finance, GK A2, second pass. Your own internal review before that.

### CX-022-r1: keep, overhaul, convert, replace or retire an existing unit: years and cost

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/34-*.md` on branch `claude/merge-batches-list` (the background; this offer is complete and holds where they differ)
- **Accepted when:**
  - the examples to the euro; correct at a rate of 0 (annuity = 1 / life); a stop lowers the available hours of that year only; the cheaper plan with a gap does not win.
- **Allowed files:** `pypsa-gui/backend/services/existing_unit_options.py`, `pypsa-gui/backend/tests/test_existing_unit_options.py`, `doc/release-notes.d/codex-cx-022-existing-unit-options.md`
- **Not allowed:** everything else, above all what many share: `models/schemas.py`, `frontend/src/api/**`, `alembic/**`, route and tool inventories, `harness/catalogue*`, lock files.
- **Branch and base:** `codex/cx-022-existing-unit-options` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the acceptance criteria. Mutants: "purchase discounted by k", "value left ignored", "the last year served one too long", "a gap priced at zero", "overhaul resets the age of the whole unit".
- **Reviewers outside Codex:** Finance, GK A2, second pass. Your own internal review before that.

### CX-027-r1: seven expansion years and 100 MW: what stops, what works (the one package with real solves)

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/27-*.md` on branch `claude/merge-batches-list` (the background; this offer is complete and holds where they differ)
- **Accepted when:**
  - each entry of that table has a test; no step is "believed to work"; the three-stage site gives the same result with and without the raised constant; run twice, same sizes within 1e-6.
- **Allowed files:** `pypsa-gui/backend/tools/measure_site_stages.py`, `pypsa-gui/backend/tests/test_site_seven_stages.py`, `doc/release-notes.d/codex-cx-027-site-stages.md`
- **Not allowed:** everything else, above all what many share: `models/schemas.py`, `frontend/src/api/**`, `alembic/**`, route and tool inventories, `harness/catalogue*`, lock files.
- **Branch and base:** `codex/cx-027-site-stages` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the acceptance criteria. Mutants: "a stage's years counted to the horizon's end", "peak of the last stage used for all"; and one expected failure turned into a pass must turn the test red.
- **Reviewers outside Codex:** GK A2, second pass. Your own internal review before that.

### CX-024-r1: an electrolyser with smallest load, standby, part load and stack change

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/90-*.md` on branch `claude/merge-batches-list` (the background; this offer is complete and holds where they differ)
- **Accepted when:**
  - the examples to four digits; at 1,000 inputs between the smallest and the rated load the lowest segment equals `hydrogen_mw`; with the same efficiency at both ends the result is today's constant efficiency; 30 MW smallest load on 150 MW: 0 and 30 pass, 15 is listed.
- **Allowed files:** `pypsa-gui/backend/services/electrolyser_curve.py`, `pypsa-gui/backend/tests/test_electrolyser_curve.py`, `doc/release-notes.d/codex-cx-024-electrolyser-curve.md`
- **Not allowed:** everything else, above all what many share: `models/schemas.py`, `frontend/src/api/**`, `alembic/**`, route and tool inventories, `harness/catalogue*`, lock files.
- **Branch and base:** `codex/cx-024-electrolyser-curve` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the acceptance criteria. Mutants: "straight line between efficiencies", "standby power also while off", "HHV and LHV factor upside down", "change by full-load hours", "a rising slope accepted".
- **Reviewers outside Codex:** GK A2, Finance (stack change), second pass. Your own internal review before that.

### CX-025-r1: the site's area as a soft limit in the least-cost calculation

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/40-*.md` on branch `claude/merge-batches-list` (the background; this offer is complete and holds where they differ)
- **Accepted when:**
  - the example, both sides of 13,072; free area 0 still solves; price 0 gives the same objective and sizes as a run without the limit; two periods with a unit that retires in between: its land counts only while it stands; `judge` and the calculation agree to 1 m2.
- **Allowed files:** `pypsa-gui/backend/services/solver/site_area.py`, `pypsa-gui/backend/tests/test_solver_site_area.py`, `doc/release-notes.d/codex-cx-025-site-area.md`
- **Not allowed:** everything else, above all what many share: `models/schemas.py`, `frontend/src/api/**`, `alembic/**`, route and tool inventories, `harness/catalogue*`, lock files.
- **Branch and base:** `codex/cx-025-site-area` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the acceptance criteria. Mutants: "over has an upper bound", "existing size counted as added", "retired unit still counted", "period weight forgotten", "margin compared with <".
- **Reviewers outside Codex:** GK A2, second pass. Your own internal review before that.

### CX-028-r1: steam in tonnes per hour, energy and let-down between two pressures

- **Team:** CODEX-A, session `gridspine-pilot-root`
- **Specification:** `.scratch/integrated-tool-2026-12-31/issues/70-*.md` on branch `claude/merge-batches-list` (the background; this offer is complete and holds where they differ)
- **Accepted when:**
  - check values to the digits of the release; at 100 points the saturation equation goes there and back to 1e-6 K; mass and energy of the let-down close to 1e-9; 0 bar gauge is 1.01325 bar absolute, saturation 99.97 C.
- **Allowed files:** `pypsa-gui/backend/services/steam_levels.py`, `pypsa-gui/backend/tests/test_steam_levels.py`, `doc/release-notes.d/codex-cx-028-steam-levels.md`
- **Not allowed:** everything else, above all what many share: `models/schemas.py`, `frontend/src/api/**`, `alembic/**`, route and tool inventories, `harness/catalogue*`, lock files.
- **Branch and base:** `codex/cx-028-steam-levels` from `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Depends on:** nothing
- **Tests and mutants:** written first; the acceptance criteria. Mutants: "gauge read as absolute", "energy counted from 0 C", "balance written on the inlet flow", "one coefficient changed in its 6th digit" for each region (the check values must catch it).
- **Reviewers outside Codex:** GK A2, second pass (checks the table against the source). Your own internal review before that.
