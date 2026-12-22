<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Guided "Grid checks" tile says "Not run yet" after the first run completes

Status: ready-for-agent
Severity: major
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

Results > The whole picture > Run grid checks, first run on a project. The tile shows the running stages, then goes back to "Not run yet" with "Run grid checks" offered again. The API at that moment: `run_job.status` completed, results present, `grid-readiness` count `after_run` = ready, 6 of 6. Seen on both templates. After a page reload the tile also says "Not run yet" for about 4 s while the count loads.

## Cause

`ChaptersSection.tsx` reads the count under `[campusElectrical, grid_readiness, project, count]`. It is read before the run (`not_run`) and nothing invalidates it when the polled campus run ends. `chapters.ts` `gridPlan` also treats a count that is not read yet (`!after`) as `not_run`.

## Suggested fix

Invalidate the count when the campus run goes from active to finished (as `wasRunning` does for the investment report), and give the unread count a loading state. Test first in `ChaptersSection.test.tsx`.
