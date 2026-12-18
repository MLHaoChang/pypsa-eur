<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LC-20c — plausibility reads the same run as the other result routes

Status: needs-triage
Type: task
Parent: LC-20 (`20-results-plausibility-check.md`), PR #851
Source: GK B on #851 (GK OK @32842b04, non-blocking follow-up).

## What

`GET /api/results/plausibility` (`routers/results.py::get_plausibility`) reads only the live network:
it refuses with `plausibility_results_unavailable` when the live dispatch is not ready or its inputs
changed since the solve. The other result routes read through `_results_run()`, which falls back to a
kept run's own snapshot (`_stale_run_snapshot`) or the active project's study solve
(`study_solve.fallback`, marked `X-Results-Source: study`).

So a project whose results the other routes still show (study solve, or a kept stale run) gets
"Solve the current network before screening" from the plausibility read.

## Decide, then do

- Whether plausibility should screen a study-solve or kept-run result at all. It needs that run's own
  solve-time loss capture (`last_lost_load`), ENS target and provenance, not the live ones.
- If yes: read through `_results_run()` and take the capture, target and freshness from the
  `ResultsRun`, keeping the read lock, the typed refusal and the explicit `source`/coverage
  disclosure. If no: say so in LC-20 and in the route docstring.

## Done when

- The plausibility read and the other result routes agree on which run they read, or the difference
  is documented and pinned by a test.
- GK B OK (route/harness).

## Obligation from assistant-assurance 30 (PR #2878, GK B A2)

The checked plausibility read digests the run before the handler runs and re-checks it at capture, in `services/assurance_records.py` `plausibility_source`. That function reads the same `PyPSAService._scoped()`, `solve_freshness` and `_state_snapshot()` as `routers/results.py` `get_plausibility`. When this issue moves the handler to `_results_run()`, move `plausibility_source` with it in the same PR. `tests/assurance_acceptance/test_p1_plausibility_checked.py::test_the_digest_reads_the_run_the_handler_reads` fails until both read the same run.

