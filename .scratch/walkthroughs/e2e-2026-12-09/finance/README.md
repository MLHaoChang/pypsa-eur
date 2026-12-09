# E2E walkthrough: Investment and finance - 2026-12-09

Owner decisions: WALK-E2E-1, WALK-FIX-1. Real app (API :8000, Vite :5173), dev admin, 1440x900, Playwright, light and dark.

## What was walked

1. Created the Renewables IPP with battery (`eh_ipp_hybrid`) from the template. Guided step 1 (blocked by the missing site location; set in the drawer), step 7 Commercial & parties (tariff, PPA contracts, Finance inputs), step 9 Readiness and run (optimisation, about 10 s), step 10 Results: NPV 13 m, IRR 8.0 % after 'Run the investment case'.
2. Opened the detail ('Investment case ›'): Participants, Investment case (headline returns, caveats, cash flows by year, in light and dark) and Business case (applied the IPP preset, filled prices, ran: P&L, NPV, IRR, 'n/a: there is no debt').
3. Read the report payload to trace every caveat to its flag code.

Not walked (budget): the data-centre and microgrid investment cases (DC 01 and microgrid 02 are filed by those walks), Expert editing of the finance inputs and PPA solve, sensitivities, the results workbook and .docx (Reports walk; SH 53 owns the report builder), chat. The intended-use map came from the 11-17 walks; the IPP case completes as it did then (NPV 12.89 M after the DC45 re-pin).

## Findings

| id | severity | what is wrong | action |
|---|---|---|---|
| 01 | minor | Guided 'Investment case ›' opens the Participants tab, not the Investment case | file (ready-for-agent) |
| 02 | minor | Three report caveats print 'A check with no description yet applies to this case.' | fix small (this walk) |
| 03 | minor | Caveat reads 'negative in period _' | fix small (this walk) |
| 04 | minor | Caveats show raw ids and an unrounded number | fix small (this walk) |
| 05 | minor | All-equity case shows DSCR, LLCR, PLCR as 'not established'; the business case says 'n/a: there is no debt' | file (ready-for-agent) |
| 06 | minor | Participants table and chips show raw ids and engine words | file (needs-triage) |
| 07 | polish | Guided step 7 for a plant is the whole Expert finance form | file (needs-triage) |
| 08 | polish | After the investment case ran, the button still reads 'Run the investment case' in the primary red | file (needs-triage) |
| 09 | minor | 'Open here' on the missing-location blocker opens a drawer titled 'Snapshot range & weightings' | file (needs-triage) |
| 10 | major | Guided shows only the project NPV (+13 M); the equity NPV is -11 M | file (needs-triage) |
| 11 | polish | IPP finance inputs show Currency year 2030 and price basis 'nominal' | file (needs-triage) |
| 12 | polish | Investment case headline amounts carry no unit or rounding | file (needs-triage) |
| 13 | polish | Business-case lines table is wider than the panel at 1440 px | file (needs-triage) |
| 14 | polish | Business-case 'Share' of all capital cost does not say fraction or percent | file (needs-triage) |

For Project setup: 09. For PG 14 / GR 11: 01, 08, 10. Shots: `shots/*.small.png`.
