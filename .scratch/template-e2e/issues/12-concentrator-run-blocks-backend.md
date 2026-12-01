<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 12 — Mining concentrator run never finishes in a usable time and blocks the app

Status: done: (a) shorter default horizon via issue 09 (b) (owner decision TE0912-HORIZON-1, branch claude/te-09-12-concentrator-window); (b) reliable Abort and responsive backend (#2091, efef038b); (c) stage and elapsed time (#1627, #1630)
Impact: high
Templates: eh_concentrator_staged (26,280 snapshots)
Found by: Expert-mode walk, 2026-11-17 (master 0ab07339)

## What

Run LOPF still running after 15 min; study still "Studying… | Abort" at 602 s while the header says "Idle". The Solve Queue shows a raw log only. API calls and project delete block (409 solver_in_flight, timeouts). Abort toast: "Could not abort the running simulation ... timeout of 2500ms exceeded". Verdict and export were not reached.

## Why it matters

One template cannot complete the journey; the single backend is unusable while it runs.

## Suggested fix

Default a representative horizon like the other templates, show stage and elapsed time, make Abort reliable, keep other requests responsive.

## Triage (2026-11-19, master 9f850d36)

Checked by code reading only; the app was not re-run. Three parts, slice them (PR-SIZE-1): (a) a shorter default horizon for the concentrator, which is issue 09 fix (b) and changes results (GK A); unblocked by the owner's call TE2E-09-SMALLER-1 (see issue 09 (b), which carries it: do it there once); (b) Abort answers within its timeout and other requests (project delete, API calls) stay responsive during the run (GK B); (c) the run shows stage and elapsed time instead of a raw log (UX). Acceptance: while the concentrator runs, project delete and API calls respond; Abort stops it with no timeout toast. No slice is blocked now.

## Comments

- Seen again 2026-11-21 (template walk, master 6b421b06): Concentrator, Guided › Run study on a 4-core, 15 GB machine: still "Studying… (up to 30 calculation steps) · 28:40 elapsed" after the first LP (interior point 24.5 min, then crossover with 124,120 infeasibilities) and a second LP had started. I clicked Abort at 30:16: no toast, no label change, and the solver was still iterating 3 minutes later; I restarted the API to stop it. Expert header said "Idle" while it ran, and the Solve Queue did not list the Guided run. Shorter horizon works: Expert › Model Horizon › Snapshot window › "Same year per period", 6-hourly (4,380 snapshots) solved in 280 s (upper bound), 254 s after a load/bound edit. That build replaced the template's per-period years with one repeated year, and afterwards Capacity Bounds said "No investment periods configured" on a Multi-period project (possibly caused by the rebuild).

## Audit (2026-11-25)

- 2026-11-25 audit: #1627 and #1630 in master log (RunStrip.tsx); no merged PR found for horizon or Abort; code not re-run.

## Part (b) done (2026-11-27, #2091, merged efef038b)

- The EH study solves its private copy under its own lock. The project's mutation lock is held only while the copy is made, so edits, autosave, project delete and the study's Abort answer during a run (`services/adequacy/eh_study.py`).
- Delete of a project whose resident context runs a study is refused with 409 before any destructive step (`routers/projects.py`).
- Tests: `pypsa-gui/backend/tests/test_eh_study_releases_project_lock.py`.
- Follow-ups:
  - Bind a private solving context that carries the project's `storage_dir`, `solver_state` and the private lock, so the study's transient marks stay off the live project (review-gk #992). A bare context hides the island config, so it was reverted in #2091.
  - Other study runners still solve under the shared lock.
  - The Guided Abort has no "Aborting…" state, and project switch or delete during a study gets a 409 rather than aborting the study (UX).

## Part (a) done (2026-11-30, issue 09 (b), branch claude/te-09-12-concentrator-window)

- Default horizon: one chronological window of 1,030 h per period from hour 6,048 (day 252), weighted 8,760 / 1,030 to the year (`eh_site.stage_network(time_base="window")`, `eh_concentrator.WINDOW_START_H` / `WINDOW_HOURS`). The full year stays `time_base="year"`.
- Measured (Guided study, 4 vCPU): year base 3,549 s for its first solve; the window's study with 6 calculation steps takes 196 s (218 s on 2 cores).
- Follow-up: the 2027 curtailment events (hours 336 and 7,680) are outside the window, so the default plans 2027 without them (ledger "time base").
