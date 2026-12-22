<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2E 1: data centre, Guided, full chain (2026-12-22, in progress)

Real app (uvicorn + Vite, Playwright, 1440x900), master f11b1555, its own app-data folder. First of two sessions: stopped at the context limit, before any fix was written.

## Inputs and headline figures (for E2E 2)

All form defaults, site 52.0, 5.0; IT 36 MW, AI training, PUE 1.3, critical share 75 %, goal 3 h/yr.

| Figure | eh_datacenter | eh_datacenter_staged |
|---|---|---|
| Expected shortfall | 44.42 h/yr (43.8 to 45.3) | 47.43 h/yr |
| Cost | EUR 44.4m a year | EUR 383.8m over the plan, valued to 2045 |
| Built | genset_new 36.67 MW, no BESS | genset 3.33 MW (2027), 12.52 MW (2035), bess_new_2035 about 0.14 MW |
| Study LCOE | 116.10 EUR/MWh | 497.41 EUR/MWh (wrong, issue 04) |
| NPV before tax | -EUR 26m | -EUR 12.1m |
| Grid checks | 6 of 6, 2 without a limit | 6 of 6, 2 without a limit |

## Stages

| Stage | What was done | Shown against API or engine | Result |
|---|---|---|---|
| Create | Both templates from the form | Projects made, defaults marked Assumed | pass |
| Sections 1-9 | Each opened once on the single hub | Text read, no figures compared | walked |
| Capacity expansion | Run study, 36 s single | Sizes, cost and shortfall equal `/api/results/eh_study`; LCOE recomputed by hand | pass; staged LCOE fails (04) |
| Reliability | Part of the study | 44.42 fits the site transformer's outage rate alone (about 0.5 % of 8,760 h) | pass |
| Grid checks | Run on both | Tile against `grid-readiness` count | fail (01) |
| Load and power quality | Generated, recorded, then IT load 36 to 30 MW | Battery C-rate recomputed (30.16 / 1.948 = 15.49); card against API after the edit | fail (02, 03) |
| Stale marking after that edit | Results opened | Study, NPV, grid checks and control all say out of date | pass, except the card in 02 |
| Control | Chapter read after grid checks (staged) | Same refusal in route and card | fail (08) |
| Investment case | Run on both | Runs straight after a study; status and NPV read | pass |
| Exports (staged) | Report .docx, bundle, NetCDF, Excel, results workbook, input workbooks, CSV, MATPOWER downloaded | Report, results workbook, NetCDF, MATPOWER contents read; bundle, input workbooks and CSV: file or sheet list only; Excel: sheet list only | fail (05, 06, 10, 11, 13) |
| Smoothing CSV | Read from the API, not clicked | 3 hourly rows, ramp 4 MW/min as on the card | pass |

## Findings

| # | Severity | Finding | Status |
|---|---|---|---|
| 01 | major | Guided "Grid checks" tile says "Not run yet" after the first run completes | ready-for-agent |
| 02 | major | Power-quality card says "Recorded: matches the current inputs" after the IT load changed | ready-for-agent |
| 03 | minor | Power-quality card sticks on "could not be read" after a passing network_busy | ready-for-agent |
| 04 | major | Staged study LCOE is several times too high: plan cost over one year of energy per period | needs-triage |
| 05 | major | Results workbook, Energy flow: the "horizon" row adds one year of each period | ready-for-agent |
| 06 | major | Study report prints the LOLE interval of the whole horizon as h/yr | ready-for-agent |
| 07 | medium | Investment case Excel export carries a stale case with no out-of-date mark | ready-for-agent |
| 08 | major | Grid-connected control can never be proposed on the data-centre template | needs-triage |
| 09 | medium | Hand-off > Specialist packet says there are no PSS/E bundles when there are | ready-for-agent |
| 10 | medium | MATPOWER export of the hub has zero load, no branches and no slack bus | needs-triage |
| 11 | minor | Results workbook: "LCOE by carrier" is 0 where the carrier served no energy | needs-triage |
| 12 | minor | Guided hides the Control chapter when the proposal is refused; Expert shows the error | needs-triage |
| 13 | medium | Project bundle promises "solve results", but a Guided study's results are not in it | needs-triage |
| 14 | polish | Small wording slips in Guided | needs-triage |

Code reviews: three subagents (sizing and reliability; grid code and control; exports, investment and chat). Their findings are marked as such where the walk did not confirm them. One was dropped: a refused "Record check" is not silent, the client shows a toast. They did not cover the PSS/E, PowerFactory and EMT writers, dc_architecture, dc_backup, the four-stage sizing loop or FMECA.

## Overlap with E2E 2 (data centre, Expert)

Its branch is `claude/e2e-dc-expert-1797910846`. It reports the same study figures on both templates. Issue 07 here is its 28 (it has a repro test); issue 05 is the first half of its 30, whose second half is storage throughput and cycles in the same file. It leaves 01, 03, 05 and 07 here to this walk, and proposes its own 01, 03, 04, 12 and 18 for its next session (its 03, the staged likely range in `ResultsCard.tsx`, also shows in Guided).

## Not reached

- **Assistant.** No turn was run. The app had no provider key in this session. The coordinator's correction to the brief (owner decision KEY-1: a key for the API process only, about one live turn per stage) was read only after the walk had stopped, so live turns were not tried. The scripted provider (`smoke/stub_openai_endpoint.py`) was connected but not used.
- **Backup and Architecture on the DC card**: read, never changed or assessed.
- **Control beyond the refusal**: UPS and BESS duties, the island study, grid-forming settings, apply.
- **Study-chain stages**: the eight-stage list appears in Guided Results once a check is recorded, all "Not run yet". Stages are recorded by the scenario bundle; "Three futures" in Improve was clicked once and nothing visible opened within 3 s (not investigated, so not a finding).
- **Contents** of PSS/E, DYR, PowerFactory and EMT files, and the equipment schedule .xlsx: only the file lists or the table on screen were read.
- **Charts** against their data; the cost, reliability and CO2 front; FMEA run; stress scenarios; re-run after an edit; bundle re-import.
- **Earlier findings** 07, 10 to 16 and 18 of the 2026-12-09 pass were not rechecked.

## Driving it again

`drive/` holds the helpers. Set `E2E_SCRATCH` to a scratch folder and copy `br.js` and `pw.js` there, start the API with `PYPSAGUI_DEV=1`, `PYPSAGUI_APP_DATA_DIR` and `PYPSAGUI_PROJECTS_ROOT` pointing there, and `env -u` any model key the app does not itself read. `node br.js` keeps a browser open; `node pw.js step.js` runs one step in it. Results belong to the sign-in session, so export the browser's cookies to `ck.json` before using `api.py`.
