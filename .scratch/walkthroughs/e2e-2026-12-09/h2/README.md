# End-to-end walkthrough: H2 hub (eh_h2_hub, eh_h2_hub_staged), 2026-12-09

Master 0c98f2b3. Dev admin, Chromium 1440x900, Guided and Expert, light and dark. Driven with Playwright; shots are `.small.png` only.

## Intended use

A grid-connected site with wind, PV, electrolyser, H2 storage and fuel cell. The user creates the project from a template, sets a site location, runs the study from Readiness and run, and reads whether the hydrogen delivery is met and what it costs. There is no reliability (LOLE) verdict for this site type (template-e2e 11). The staged variant grows the offtake 10, 18, 25 MW over 2027, 2030 and 2035. Guided and Expert headlines should agree (template-e2e 18). The hydrogen cost headline is being changed by GR 11 (#2413).

## Steps walked

1. Projects home, New project, From template, 'Industrial Hydrogen Hub': project created and opens in Guided with the tour (shot 05).
2. Section 1 Project & site: blocked by 'The site has no location' (shots 06, 07, finding 01). Entered 51.95 / 4.14, confirmed: blocker cleared.
3. Sections 2 to 8 read: carriers, connection (200 MW), loads (43.65 MW process, 25 MW H2 offtake), assets, time series, commercial, scenarios. Raw ids and jargon noted (02, 12).
4. Section 9 Readiness and run: Run study, solved in under a minute, toast 'Reliability study finished' (shot 11, finding 03). LP objective EUR 7.6 m.
5. Section 10 Results: no-verdict note, cost EUR 7.6 M, hydrogen EUR 1.6/kg, sized design, risks (findings 04, 07, 08, 09). Dark theme checked (shot 41): no contrast problem found.
6. Expert: canvas, bus table, Results Summary (shot 21): findings 05, 06, 11, 13.
7. Staged template: same path; 504 snapshots; run finished; cost over plan EUR 120 m, hydrogen EUR 2.59/kg, three build stages sized (shot 32).
8. Duplicate create: the second 'Industrial Hydrogen Hub' is refused, and the toast offers 'Open the existing project' and a numbered copy (shot 50). No finding.

Not walked: Reports download (owned by Reports/exports), the investment case run, Expert field edits, the fuel-cell lever (#2407).

## Findings

| id | severity | finding | disposition |
|---|---|---|---|
| 01 | minor | Guided Project & site: the template cannot run until a site location is set | fix-small |
| 02 | minor | Guided Start card of both H2 templates says 'Fmea top ranks them, redundancy can add a spare | fix-small (after #2407 merges) |
| 03 | minor | After Run study on an H2 hub the toast says 'Reliability study finished' and the results card says 'From the r | fix-small |
| 04 | minor | Section 10 order: VERDICT label, a disclaimer, 'WHAT WE ASSUMED (17)' with five rows, and only then 'No reliab | file |
| 05 | major | Same solve, three cost figures: Guided 'Yearly cost of this design' EUR 7 | file for GR 11 / te 51 |
| 06 | major | Expert Results Summary says 'Reliability: 0 MWh unserved of 348 | file |
| 07 | minor | 'Cost of hydrogen EUR 1 | file for GR 11 |
| 08 | minor | 'Biggest risks': 1 Grid import about EUR 142 k per year; 2 Electrolyser, not counted (outside the electricity  | file |
| 09 | polish | LCOE and Curtailment cards say 'Checked figures are off on this installation; an administrator can turn them o | file |
| 11 | minor | After confirming latitude 51 | file |
| 12 | minor | Guided sections show wind_farm, solar_park, h2_storage, grid_import, process_load, h2_offtake and, in assumpti | file (known: template-e2e 05) |
| 13 | minor | After a Guided run Expert shows 'Results · Run a simulation to enable' on the canvas while the Results page ho | file (known: template-e2e 16) |

Counts: major 2 (05, 06), minor 9 (01, 02, 03, 04, 07, 08, 11, 12, 13), polish 1 (09); 12 findings. Finding 10 was withdrawn: the toast already has the actions. Fix-small result: only 02 is fixable by me and it waits for #2407; the rest sit in other builders' files, need a design call, or are known issues, so they are filed `needs-triage`. Findings 05 and 07 go to GR 11 (#2413) / te 51 (#2414); 02 waits for #2407; 04 and 06 sit in #2409's files; 12 and 13 are known te issues.

## Shots

`shots/05-created`, `06-start`, `07-openhere`, `11-afterrun`, `21-eresults`, `32-staged-res`, `41-dark-res2`, `50-dup` (all `.small.png`).
