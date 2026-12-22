# End-to-end walk: hydrogen and ammonia templates, 2026-12-22 (in progress)

Master f11b1555, uvicorn and Vite, Chromium 1440x900, dev admin, real HiGHS solves. The session stopped at its context limit; no fix is finished and no PR is open.

## Steps with evidence

| Stage | eh_h2_hub | eh_h2_hub_staged | eh_ammonia_staged |
|---|---|---|---|
| Create, set site | pass | pass | pass |
| Solve (Guided Run study) | pass: 33 s, 7.6086 M EUR, same as the study file | pass: 120.29 M EUR, same as the study file | started, still running at hand-off |
| Product cost | pass: 1.603 EUR/kg, API and hand sum agree | fail: 2.594, should be 2.338 (01) | not read live; review: LCOA 439.09 EUR/t matches its oracle, LCOH fails (01) |
| Reliability | no-verdict note shown in Guided; Expert contradicts it (old 06, 08) | note shown in Guided | note shown in Guided |
| Front | fail (02) | not run | not run |
| Investment case | pass: NPV -1.84 M EUR in the UI and the xlsx | not run | not run |
| Grid code | pass after a forced re-run (06): 15.54 Mvar band = 0.48 x 32.37 MW, the peak import Guided shows | not run | not run |
| PSS/E pack | one of the packs (hour 146) opened, .raw is readable; dispatch not compared | not run | review: none, no island hours |
| Control | island study result shown in Expert (5.6 M EUR a year for seamless); control strategy not opened live (17) | not run | not run |
| Exports | all 8 files downloaded and listed; MATPOWER fails (14), results workbook checked against the solve | not opened live | not opened live |
| Assistant | not run | not run | not run |

## Mode comparison (eh_h2_hub, after the Guided run)

| Item | Guided | Expert | Agree |
|---|---|---|---|
| Yearly cost | 7.6 M | 7.61 M, beside Total system cost 9.02 M | the gap is the 1.413 M cost of existing capacity; Summary says so under Cost by technology |
| Hydrogen cost and output | 1.60 EUR/kg, 750 kg/h | same | yes |
| Built wind, solar | 28.26, 55.93 MW | Summary 28, 56 MW; Build tab "0 assets expanded" | no (05) |
| Reliability | no verdict for this site type | "0 MWh unserved of 348.93 MWh allowed" | no |
| Staleness after an edit | not walked | not walked | review found a mismatch (19) |

## Findings

"live" = seen in the app or in a downloaded file. "review" = reproduced in-process by a subagent and not checked in the app.

| id | severity | finding | evidence | status |
|---|---|---|---|---|
| 01 | major | staged lcoh charges unbuilt electrolysers | live | ready-for-agent |
| 02 | major | front skipped silently | live | ready-for-agent |
| 03 | minor | data centre cards on hydrogen hub | live | ready-for-agent |
| 04 | major | quiet read busy race | live | ready-for-agent |
| 05 | major | expert build says nothing expanded | live | needs-triage |
| 06 | major | adding grid scope discards study | live | needs-triage |
| 07 | minor | drawer covers run button | live | needs-triage |
| 08 | minor | fmeca says study not run | live | needs-triage |
| 09 | critical | negative design cost when shedding | review | needs-triage |
| 10 | major | unmet hydrogen reads as cheaper | review | needs-triage |
| 11 | major | study lcoe and buy in ignore period years | review | needs-triage |
| 12 | major | haber bosch second input ignored | review | needs-triage |
| 13 | major | horizon sums labelled per year | review | needs-triage |
| 14 | major | matpower export wrong | live | needs-triage |
| 15 | major | exports after a study | live | needs-triage |
| 16 | major | network tariff shown as profit | review | needs-triage |
| 17 | major | control strategy never proposed | review | needs-triage |
| 18 | major | island ride through false pass | review | needs-triage |
| 19 | major | expert study panel not marked stale | review | needs-triage |

## Earlier issues (e2e-2026-12-09/h2)

01 is fixed. 02, 03, 04, 06, 09 are unchanged. 05, 07, 08, 12, 13 are partly fixed. 11 was not rechecked. Each file has a "Recheck" line.

## Not reached

- Assistant, every stage. The app has no provider key; a scripted test provider (`smoke/stub_openai_endpoint.py`, profile `stub-openai`) is set up but no turn was sent. Live turns are not tested.
- eh_ammonia_staged results; both staged hubs in Expert and beyond the solve.
- Opening a project solved in Expert in Guided; staleness after an edit, in either mode, live.
- Generated and study reports, equipment schedule and specialist packet contents, live.
- Charts against their data; dark theme.
- The three "applies or not" messages for control and grid stages on the staged hubs, live.
- `tests/test_product_cost_active_years.py` is a draft: all 6 cases stop with StopIteration (no row named "new"), including the one that should pass today, so its fixture is wrong and it proves nothing yet.

## Repro scripts

`repro/rev-*` are the review subagents' scripts, `repro/walk` the browser driver, API client and network oracle. They were written in a session scratch directory and hold its absolute paths, so change those first. `rev-cost/env.sh` was left out.

## GK B (113) plan verdict for 01 and 04: GO, with conditions

- L1: use `period_utils.active_period_years` for a row's by_period capex and fom; the row total is the sum of its periods, the fleet the sum of its rows. No fixed cost keeps `total_years_factor`. VOM and electricity unchanged.
- L2: `capex_eur_per_year` stays an annual rate. Check every reader that multiplies it by the horizon (frontend, reports, workbook, chat); name the result in the PR body.
- L3: tests with literal values: built in period 2, retired after period 1, never active (no cost, no division by zero, LCOH null when it made nothing), `active=False`; unequal period lengths; flat networks byte-equal. Say whether vintage-expanded units (`n.meta["vintage_results"]`) reach this code; if so, test one.
- L4: each electrolyser's horizon fixed cost equals asset_economics. Before and after template figures in the PR body (MONEY-YR-SEED-1). An LCOA test that gives the Haber-Bosch a fixed cost.
- L5: `_quiet_read` waits only when `_quiet` returns None or the epoch moved: short sleeps, 1 s monotonic deadline in total, never while holding a lock. First check that every caller is a sync route. A read that raises while the epoch held still raises at once. A solve known to be running gets its 409 without the wait.
- L6: tests: lock released within the bound gives 200; lock held gives 409 within the bound (fake clock); a write landing mid-read is retried, never served; the read's own error is raised without a retry.
- At the trial merge run the lcoh, lcoa and asset_economics suites, test_report_chapters, the results-workbook tests and the smoothing route tests.

## Assistant turns (KEY-1)

For live turns the API may be started with ANTHROPIC_API_KEY set from PROBE_ANTHROPIC_KEY, for that process only; never print or commit the value. About one live turn per stage, the scripted provider for the rest. Not tried in this session.
