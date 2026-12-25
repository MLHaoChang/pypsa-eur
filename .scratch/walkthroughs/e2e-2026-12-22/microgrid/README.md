# E2E walkthrough: island microgrid, concentrator, generic site - 2026-12-22

Master f11b1555, dev admin, Chromium 1440x900, light. Status: **partly walked**; see "Not reached".

## Steps with evidence

| Stage | Template | What was done | App | API or hand check | Result |
|---|---|---|---|---|---|
| Set-up | `eh_microgrid` | Guided 1 to 9, site set in the drawer | ready to run | flow route | pass; false read errors in 4 and 5, fixed here |
| Capacity expansion | `eh_microgrid` | Guided study, 6 solves | EUR 3.5 m/yr, BESS new 7.52 MW | objective 3,473,806 = 724,467 capital + 2.75 m running; 10,574 MWh diesel x 0.27 = 2,855 t | pass |
| Reliability | `eh_microgrid` | same study | 87.6 h/yr, not certified | 1 % x 8,760 h = 87.6 | pass in Guided; Expert hid it |
| Control | `eh_microgrid` | cost-of-islanding study | EUR 184 k | 3,657,931 - 3,473,806 = 184,125 | pass |
| Grid simulation | `eh_microgrid` | campus file drafted, campus run | 6 of 6 checks, 10 island hours viable | island report, no part missing | pass; see 02 |
| Finance | `eh_microgrid` | investment case after the campus run | EUR 3 m before tax | tax `not_established` | fail, 16 |
| Export | `eh_microgrid` | investment case workbook opened | tax note names the missing class | n/a | pass |
| Capacity, reliability | `eh_microgrid_staged` | Guided study, 6 solves, Expert Summary | EUR 35.53 M discounted, EUR 51.0 M summed, 87.6 h/yr | 35,534,151; 50,977,641; 43.18 + 7.80 = 50.98 | pass; per-stage certificate 0, 01 |
| Reopen | `eh_microgrid` | opened again after another project, never saved | not read on screen | study kept, dispatch gone | noted |

Code review: three subagents (island and control; sizing and reliability; exports, reports and finance). They ran scripts on projects built from the templates, not the app. Scripts are in `repro/`; they were written for a scratch folder, so their paths need adjusting.

## Guided and Expert

| Figure or state | Guided | Expert | Agree |
|---|---|---|---|
| Verdict | Not certified, 87.6 h/yr, goal 3 | Summary '0 MWh unserved of 27.67 MWh allowed'; Adequacy 'LOLE 0.0 h/yr' | no: Summary fixed here, Adequacy is 17 |
| Yearly cost | EUR 3.5 m | EUR 3.47 M | yes |
| BESS new | 7.52 MW | 7.5 MW in Results, 0 MW on the canvas | no, 19 |
| Hour-by-hour operation | Solved | results shown, canvas 'Run a simulation to enable' | no, 19 |
| Cost of island capability | EUR 184 k | EUR 184 k | yes |
| Grid checks | 'have not run' while still loading, then 6 of 6 | pass | fixed here |
| Capital cost, staged | not shown | EUR 43.18 M 'per year', the 18-year sum | fixed here |

## Fixed on this branch

1. Power-quality and assumptions reads answered `network_busy` when another read held the lock, so the card said it could not be read.
2. 'The candidates could not be read' on sites without a data-centre load.
3. Expert Summary: the study's failed verdict leads the reliability row.
4. Grid-checks tile: reading or unreadable is no longer 'have not run'.
5. 'No tax pack' when a pack is set but misses an input.
6. Shortfall range per year, not per horizon (process 03), in both modes.
7. Staged capital cost is no longer labelled 'per year'.

Fixes 3 and 6 reached master first in #3056; the code there is the one kept.

## Findings

| id | severity | finding | status |
|---|---|---|---|
| 01 | major | Staged projects: the certificate's per-stage shortfall is 0 while the total is 87.6 h/yr | ready-for-agent |
| 02 | major | Island checks count idle diesels as online; six hours fail without them | needs-triage |
| 03 | major | An island study that skipped its checks reads as a pass | ready-for-agent |
| 04 | major | Editing island settings or cuts does not make the solve out of date | ready-for-agent |
| 05 | major | Grid study ignores control edits made after the campus draft, even on a rerun | ready-for-agent |
| 06 | major | The cost-of-islanding study wears the campus run's freshness | ready-for-agent |
| 07 | minor | Island engine: survival check, cuts verdict, cut estimate | ready-for-agent |
| 08 | major | Staged projects: the study LCOE is about 6 times too high | ready-for-agent |
| 09 | major | Evidence report prints the 18-year interval as h/yr | ready-for-agent |
| 10 | minor | The lever table goes after an unedited solve; the duration lever misstates its cost | ready-for-agent |
| 11 | major | Curtailment counts plant that is not built yet | ready-for-agent |
| 12 | major | Reports on staged projects lose capacity, dispatch and prices, with a false reason | ready-for-agent |
| 13 | major | Concentrator workbook adds tonnes to GWh | ready-for-agent |
| 14 | major | Investment case and network exports do not say they are out of date | ready-for-agent |
| 15 | minor | Workbook Opex without the tariff, yearly sums called horizon, MATPOWER without load | ready-for-agent |
| 16 | major | Running the grid study costs the investment case its after-tax figure | needs-triage |
| 17 | major | Expert > Reliability > Adequacy shows 'LOLE 0.0 h/yr' and folds the failed verdict away | needs-triage |
| 18 | minor | An island is asked for grid data and told to run a study it ran | needs-triage |
| 19 | minor | Canvas: 'Run a simulation to enable' after a finished study; island loads called 'Data hall' | needs-triage |

Earlier findings rechecked: microgrid 01, 04, 07 still there; 03 done; process 03 still there, screen half fixed here. Not rechecked: microgrid 05, 06 and 08; process 01, 02, 07, 08, 09, 11.

## Not reached

- `eh_concentrator_staged`: created, never opened or run in the app. A subagent's study run passed 400 s and was stopped.
- `eh_site` (hospital): the Guided study finished; its results were not read in the app.
- `eh_microgrid_staged`: grid study, control, investment case and exports in the app.
- The assistant: no turn was run, live or with the stub provider.
- In the app: reports, results workbook, NetCDF, Excel and MATPOWER contents; charts and the 3D site against their data; dark theme; operating reserve switched on; the grid-forming recommendation; edit-then-stale checks.
- Review of the UI readers in a browser, and of the assistant's code.
