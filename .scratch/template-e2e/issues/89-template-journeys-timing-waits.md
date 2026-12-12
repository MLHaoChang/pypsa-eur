<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Template journeys fail on short fixed timeouts

Status: done
Review: GK B
Blocked by: none
Size: S
Type: bug
Source: CI job "GUI template journeys (browser)" on #2654, #2672, #2656, #2653

## What is wrong

Steps failed on PRs that touch no journey code, and passed on a re-run:

- eh_microgrid, "Results > Operation: Run the solve without a location is disabled...": a
  bare `group.click()` and the `Operation` click used the 8 s page default, and the sidebar
  loop gave up after 6 tries of 0.5 s plus a 3 s click each.
- Guided section 9 ("N of 2 calculation steps"): the study-size input waited 1.5 s.
- The other readiness, drawer and Grid study waits in the script carried `{ timeout: 1500 }`.

Cause: the waits are conditions (an element appears, a section opens) with bounds sized for
an idle machine. On a loaded runner the page settles after the bound, so the step fails on
timing. This is journey timing only: no app code was found racing. Local runs (idle,
about 16 s per template) pass, so the failure only shows under load.

## What done looks like

- Every UI-condition wait uses `UI_WAIT_MS` (30 s) in `template-journeys.mjs`; each returns
  as soon as its condition holds, so passing runs are no slower.
- The Results step waits on the row, the group and the disabled state, not on fixed sleeps.
- The 300 s step cap is unchanged; no step is skipped.
- Journeys pass on repeated runs under CPU load (six concurrent runs, eh_microgrid and
  eh_ammonia_staged).

## Comments

GK B (96), plan OK with conditions:

- T1: the disabled check polls the locator (`isDisabled`, 250 ms, bounded by `UI_WAIT_MS`), not a bound element handle, which goes stale if the button re-renders.
- T2: the Results step's other short waits (15 s, 5 s) and the 20 s and 15 s download and response waits now use 30 s or 60 s.
- T3: waits only. The page default (8 s), the 300 s step cap, `SHORT_BUDGET_S` and the step list are unchanged. A 30 s bound can hide a UI slowness regression: these journeys are not a timing test.
- T4: eh_ammonia_staged under load is recorded in the PR.
- T4 result: eh_ammonia_staged is not a UI-wait failure. Alone on a 4-core box it passes in 208 s (24/24) of the 300 s cap; three concurrent runs hit the cap at "wait for the verdict" (the solve itself, 17/18). That step is compute-bound on a loaded runner, so this fix does not cover it, and the cap stays at 300 s. The CI journey job is green on the PR head for all templates; eh_microgrid passed 6/6 under six concurrent runs.
