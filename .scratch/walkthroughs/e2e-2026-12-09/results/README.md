# E2E walkthrough: Results display - 2026-12-09

Owner decisions: UX2-WALK-1, WALK-E2E-1, WALK-FIX-1, THEME-SHOTS-1, VERDICT-PR, USE-2. Real app (API :8000, Vite :5173), dev admin, 1440x900, Playwright, Guided and Expert, light and dark. Already filed elsewhere and not repeated: finance-2 04/05, MG-02, DC-02, FIN-10, guided-results 10/18. Reports and exports belong to the Reports walk (#2436/#2443).

## What was walked

1. **Data-centre template** (`eh_datacenter`, placed at the harness site, dispatch solve 6 s): every Results tab (16: summary, overview, capex, dispatch, loadflow, prices, emissions, adequacy, fmea, investment, flows, loadshape, grid_code, electrical_design, island, grid_risk) in Guided and Expert, light. Dark: Guided summary, capacity, commercial & finance, dispatch; Expert summary, capex, dispatch, prices, investment, adequacy.
2. **Microgrid template** (`eh_microgrid`, 2 s solve): Guided summary, capex, commercial & finance (investment case), adequacy, light.
3. **Out of date (#2409)**: after a generator marginal-cost edit, every Results read answered `X-Results-State: out_of_date` (12 endpoints seen: headline_kpis, cost_breakdown, statistics, billing, value_flows, lost_load, displayed/capex ...). Guided and Expert both show the band 'Out of date: these figures are from the last run, before your latest edits' with the pill on the source line, on summary, capacity, commercial & finance and reliability. 'Run the optimisation' (Guided) and 'Run the solve' (Expert) re-solve and clear it in both modes. Works as designed; no finding.
4. **New/reset**: tab bar '+' > New project > Blank, from a solved project. Results show 'Not run yet' / 'No results yet' and the three result reads answer 204. The solve status did not clear (finding 01, fixed).

Not walked: chat; reports, exports and the .docx (Reports walk); the IPP, H2, campus and grid templates; the headline LCOE and curtailment tiles with checked figures on (they are off on this installation: finding 03); 'Reset Network' on the Import/Export page (no button reaches it in the app today, only `?mode=new` and the New project dialog); results of the left project after New (not re-read); the reliability study tabs with a study run (the DC study was not run; finance-2 covers the DC study and sensitivities).

Observations, not findings: a backend restart loses a project's unsaved solve (the project says 'Unsaved'); the first-use tour overlays a new project; Guided marks the tabs it opens from the hub 'ADVANCED' by design; the cohesion harness waits 700 ms and so photographs the tiles as grey skeletons (they fill in about 2 s; not a defect).

## Findings

| id | severity | what is wrong | action |
|---|---|---|---|
| 01 | minor | New project keeps the previous solve's status: header 'solved · 3.37 s' above 'No results yet', status endpoint says completed | fixed in PR |
| 02 | minor | Guided Results > Summary is titled 'Reliability results / FMEA risk results' | file (needs-triage; P29 header is locked by a test) |
| 03 | polish | 'Not available for this run' tiles tell an administrator to ask an administrator, 2 of 5 tiles | file (needs-triage) |
| 04 | polish | 'System mean' price is the unweighted mean of the bus means | file (needs-triage; price owner) |

Counts: 2 minor fixed or filed as minor, 2 polish. Owners: none of 02-04 sits in a live builder's area (guided-results 10/18, MG-02, DC-02, FIN-10 untouched). Fix PR: 01 (`services/pypsa_service.py`, 6 lines + test). Shots: `shots/*.small.png`.
