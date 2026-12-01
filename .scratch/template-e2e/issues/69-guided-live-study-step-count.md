<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 69 — Guided study shows no live "N of M calculation steps" while it runs

Status: ready-for-agent
Impact: medium
Templates: all Energy Hub templates (Guided section 9, Readiness and run)
Found by: te 09 (a) (2) landing #2178, 2026-12-01; remainder of issue 09
Model: Opus. Review: GK A (runner), UX 36 (wait line). Plan to GK A first.

## What

`GoalStudyRun.tsx` shows "Studying… N of M calculation steps" from `pipeline.solves_consumed` and `pipeline.budget_solves`. The running study record carries `report=None` until the study ends, so that branch never shows during a run: the user sees "Studying… (up to M calculation steps)" until the end.

## Do

- The running study record (`eh_study.py` / the study runner) reports `pipeline.solves_consumed` and `budget_solves` while the study runs.
- `pypsa-gui/frontend/scripts/template-journeys.mjs`: turn the `L.skip(ctx, 'running line "N of 2 calculation steps"', …)` added in #2178 into a step that waits for "of 2 calculation steps" during the run.

## Done when

The template journey asserts the live count on every template, and a backend test pins the running record's count.
