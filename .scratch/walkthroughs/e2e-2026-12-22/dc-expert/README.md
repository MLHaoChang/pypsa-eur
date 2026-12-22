# E2E audit: data-centre template, Expert mode, 2026-12-22

Status: in progress, handed off at the context limit. No fix is built and no PR is open yet.

Master f11b1555, real app (uvicorn and Vite, Playwright, 1440x900, light), real solves. Projects: `eh_datacenter` and `eh_datacenter_staged`, both at 52.3, 4.9.

## Steps walked

| Stage | Did | Shown | API or engine | Result |
|---|---|---|---|---|
| Set-up | Created both from the template; the header's 'no location' link opened the right section | Location confirmed, warning cleared after a few seconds | Buses at 52.3, 4.9 | pass |
| Capacity expansion, single | Run study, Results | Total 44.4 M EUR, new build 2.21 M EUR/yr, gas 77 MW (37 new) | `cost_breakdown` total 44,399,999; capex 2,208,643 | KPIs pass; Build tables fail (02) |
| Capacity expansion, staged | Same | Total 578 M EUR, gas 56 MW (16 new) | KPIs not compared with the API | tables fail (02), labels fail (11) |
| Reliability, single | Summary, Stress & FMEA | FMEA tab 44.4 h/yr, range 43.8 to 45.3 | `mc_lole_h` 44.42, CI [43.80, 45.29] | FMEA tab pass; Summary fail (01) |
| Reliability, staged | Same | 47.4 h/yr, range 606.6 to 1,101.0 | CI is per 18-year horizon | fail (03) |
| Grid study | Drafted the campus file, ran the study (56 s) | Grid import transformer 42.62 MVA, buy 63 MVA; IT_BUS 23.32 kA; 6.80 M EUR | Transformer rows and 6,800,100 EUR in the campus state agree | pass |
| Island study | Ran UPS-bridged | Baseline 32 M EUR, island capability 2.3 M EUR/yr | 32,435,649 and 2,264,967 | pass |
| Grid-forming | Opened; pressed Recommend | No proposal (06) | `control_strategy.state` incomplete | blocked; the outcome of Recommend was not established |

The island baseline (32.4 M EUR) differs from the hub's cost (44.4 M EUR). The cause was not traced.

## Exports opened

| File | Checked | Result |
|---|---|---|
| PSS/E RAW, hour 0 | Loads, transformer impedances on the 100 MVA base, unit ratings | these agree with the campus file; genset status and grid source impedance fail (33, 34) |
| DYR v33 and v35, SEQ, CON, EMT gensets, Thevenin and transformer sheets | Read; genset ratings, H and reactances agree with each other | no fault seen; no other EMT sheet was read |
| PowerFactory DGS, hour 0 | Loads and transformers; load flow 39.80 MW, 14.34 Mvar at the connection | these agree with the campus run; gensets lack fault data (35) |
| Equipment schedule xlsx | Against the Investment table | fail (07) |
| FMECA xlsx | Against the tab | agrees with the tab; both lack genset_new (02) |
| Results workbook | Cost, energy, prices, electrical design, FMEA | FMEA sheet fails (08); the rest read agrees |
| Network xlsx | Sheet list only | not checked |

Gensets at 0 MW in the RAW: see 33.

## Mode comparison (single hub, one run)

| Figure | Guided | Expert | Agree |
|---|---|---|---|
| Reliability verdict | Not certified, 44.4 h/yr vs 3 | Summary: 0 MWh unserved of 382.44 allowed | no (01) |
| Expected shortfall and range | 44.4; 43.8 to 45.3 | Stress & FMEA: same | yes |
| Yearly cost | 44 M EUR | 44.40 M EUR | yes |
| New genset | 36.67 MW | Summary 37 MW; Build tab none | no (02) |
| Biggest risk | Site transformer, about 7 M EUR/yr | FMEA: site_transformer 7.0 M EUR/yr | yes |
| LCOE | Not available (checked figures off) | Same words | yes |
| Run named | Reliability study, 03:45 | Same | yes |

Not compared: staged project in Guided, anything after an edit or a second solve, investment, grid study, control and study-chain stages.

## Findings

'walk' was seen in the app. 'code review' was reproduced by a script in `repro/`, and not rechecked in the app.

| Id | Severity | Finding | Source |
|---|---|---|---|
| 01 | major | Expert Summary hides a failed reliability certification | walk |
| 02 | major | After Run study the Expert capacity tables, FMECA and COPT leave out what the study built | walk |
| 03 | major | Staged likely range shows 18-year hours as h/yr | walk |
| 04 | minor | Status bar reads Idle while a reliability study runs | walk |
| 05 | minor | AC power flow tab says the network has not been solved, above solved energy figures | walk |
| 06 | major | Control strategy cannot be proposed on the stock data-centre template | walk |
| 07 | major | Equipment schedule disagrees with the Investment table of the same run | walk |
| 08 | major | Results workbook FMEA sheet drops the study's link outages | walk |
| 09 | major | Multi-period CAPEX charges every vintage from the parent's build year | code review |
| 10 | major | FMECA and RBD credit retired or inactive units | code review |
| 11 | major | Staged horizon totals are labelled per year | code review |
| 12 | major | Asset costs are cached across projects | code review |
| 13 | minor | Total investment (PV) is always unavailable on both templates | code review |
| 14 | major | The island study never goes out of date | code review |
| 15 | major | Solve status stays fresh after a value edit | code review |
| 16 | major | Chat get_adequacy_results does not say a result is out of date | code review |
| 17 | minor | Study-chain stepper left open keeps Done after an edit | code review |
| 18 | minor | Stress & FMEA marks the study out of date after a solve with no edit | code review |
| 19 | minor | Guided CO2 figure is unmarked beside an out-of-date LCOE | code review |
| 20 | minor | Chat campus_run_study accepts k values the route refuses | code review |
| 21 | major | Architecture Compare mixes the new spec with the old saved load | code review |
| 22 | major | Power-quality screen counts UPS losses twice | code review |
| 23 | major | Intent comparison drops the checkpoint dip when a swing field is typed | code review |
| 24 | minor | Guided says after shaping when shaping is off | code review |
| 25 | minor | Backup and Architecture results stay current after their inputs change | code review |
| 26 | major | LCOE divides new-plant cost by all owner energy | code review |
| 27 | major | Business case refuses after a Guided study-only run | code review |
| 28 | major | Investment-case workbook exports a stale report with no warning | code review |
| 29 | major | Project report leaves out solved capacity, dispatch and storage | code review |
| 30 | major | Workbook horizon energy ignores period length | code review |
| 31 | minor | Workbook and carrier economics: missing storage, zero LCOE, fixed EUR label | code review |
| 32 | major | Transformer sizing drops load-flow cases that do not converge | code review |
| 33 | major | PSS/E case shows standby gensets as running | code review and exported file |
| 34 | major | PSS/E RAW grid source impedance is hard-coded | code review and exported file |
| 35 | major | PowerFactory export writes gensets as static generators | code review and exported file |
| 36 | major | Grid-readiness rows from an outdated study still read pass | code review |
| 37 | minor | Equipment schedule is not marked stale after a grid-code change | code review |
| 38 | minor | A failing switchgear row can show a healthy bus's numbers | code review |

E2E 1 (Guided) says it plans to fix 28, and the Energy flow part of 30, in its own PR. Its study figures on the same templates match these: 44.42 h/yr, 44.4 M EUR and 36.67 MW; staged 47.43 h/yr.

## Not reached

- Dispatch solve, investment case, business case.
- Backup Assess, architecture Compare, intent comparison, frequency cuts, applying grid-forming settings, joint optimisation.
- Load smoothing, torsional, power quality, and every study-chain stage in Expert (all read 'not run').
- Assistant: no turn was run. The coordinator's correction to the brief says owner decision KEY-1 applies: start the API with `ANTHROPIC_API_KEY="$PROBE_ANTHROPIC_KEY"` for that process only, about one live turn per stage, and the scripted provider (`smoke/stub_openai_endpoint.py`) for the rest.
- Reports, project bundle, NetCDF, CSV and MATPOWER exports; charts against their data; the expert catalogue; dark theme.
- Staged project: grid, island and control.
- Old findings DC-02, 07, 13 and 16 were not rechecked.
- Code review did not reach: EMT judge and results, background harmonics, contingency list, the harmonic, flicker and reactive engines, and most of the grid and electrical UI readers.
