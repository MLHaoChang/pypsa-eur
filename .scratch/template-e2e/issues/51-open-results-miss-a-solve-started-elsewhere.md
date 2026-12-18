<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 51 — Open Results pages miss a solve started elsewhere; "No results yet" after a backend restart

Status: done
Impact: medium
Templates: DC staged (seen there; likely all)
Found by: te 18 shot run and its diagnosis, 2026-11-28 (#2140)

## What
- A solve started through the API (not from the open page) is not noticed by an open Expert Results page. Its figures stay as they were until the page remounts.
- After an API solve or a backend restart, Expert Results showed "No results yet" with no action, while the header said "Run study (1 out of date)". This was seen once in the shot run and has **not** been reproduced.

## Not this issue
The Summary's "No cost breakdown / No capacities for this solve" next to an "Out of date" pill is fixed in #2140. That PR moves the statistics query under the results root, so a solve's end refreshes it, and makes an empty part say "Out of date" while the results are out of date.

## Next
Reproduce the restart case first (diagnosing-bugs skill): restart the API with a solved project open on Expert Results, then read `/simulation/status`, the flow's results freshness and the results routes. A solve started through the API needs the page to learn of jobs it did not start, e.g. by polling the job queue.

## Comments

Triage 2026-12-01: restart case unreproduced; reproduce first with diagnosing-bugs; duplicate id 51.

**2026-12-08** Re-triage (coordinator): reproduce first with the diagnosing-bugs skill.

**2026-12-11** Reproduced and fixed (branch `claude/issue51-results-solve-elsewhere`).
- Loop: a Playwright script against the live app (API :8000, Vite :5173). It opens a solved project on Expert Results, then solves through `POST /api/simulation/run` or `POST /api/simulation/queue` with another marginal cost. The Summary stayed at €12.0 k while the API said €24.0 k, and the page made no request after the solve ended. Both routes were red.
- Cause: Results read `/simulation/status` only while it already saw `running`, so a solve it did not start never reached it. The queue poll stops while idle too.
- Fix: `hooks/useResultsStatus.ts`. Results polls the status every 10 s while idle. When the status names a new solve, it refreshes the results root, the flow, `meta` and `resultsBundle` in place. A new solve means the status left `running`, holds a different fresh solve, or moved to `idle` or `failed`. For a solve the page did not run, a `role="status"` cue beside the solve pill reads "Updated from the solve that finished <runWhen>." and clears after 10 s or on the next pointer or key press (UX plan point 2). While an outside solve runs, the page shows the app's usual running state within one idle poll. Test: `hooks/useResultsStatus.test.tsx`. Shots: `.scratch/template-e2e/issue51-shots/`.
- Restart case, DC staged (autosave off): solve through the API, restart the API, page left open. The open page kept the lost solve's €578 M while `/simulation/status` read `idle`/`none`. Now fixed: the `idle` transition refreshes it. After a reload, "No results yet: run the model…" is the truthful state, because the solve was never saved; Run is in the header. The "Run study (1 out of date)" header beside it did not reproduce: the header read "Run study" with no count in every step tried (fresh, after the API solve, after the restart, after the restart and a reload).
- A topology edit also turns the status `idle`, so an edit made outside the page now clears its figures the way the status bar's "Results cleared" path already does for edits it sees.
