# E2E walkthrough 2026-12-09: Reports and exports

Walked by the Reports and exports session. App from the dev backend + Vite, signed in as the dev admin, desktop width 1500 px, Expert and Guided, light and dark.

## Steps walked

1. Created two projects from templates (Industrial Hydrogen Hub, Data Center Energy Hub), confirmed the site location, solved each (optimal) and ran the investment case (IC).
2. Downloaded and read the text of: results workbook (default and all tabs; both projects), IC workbook, IC report JSON, network exports (NetCDF, CSV zip, Excel, MATPOWER), input workbook template, data-request workbook, and the evidence study report as .docx and .pdf (21 pages, read with pdftotext).
3. In the UI (Expert): Results & hand-off > Reports (empty state, "Create evidence report", Upload template / Export .docx / Export PDF controls), Hand-off > Exports chooser, results-workbook picker (light and dark), a real browser download of the workbook. In Guided: step 10 Results & reports.
4. Not covered: the LLM-generated report (`Generate report…`, no API key here), Word round trip and comments, decision-study reports (desktop-only), report variants (no study; the route answered 0 rankable), the PSCAD and DGS exports (Grid studies area), PDF page images (read as text only).

## What worked

- Every export returned a file that opens: all workbooks load in openpyxl with native charts (Overview 2, Dispatch 2); the IC workbook has live NPV formulas; unsupported figures say `not_established` instead of a number.
- The Exports chooser is clear in light and dark; the workbook picker pre-ticks the cards' tabs and explains the unavailable ones ("Not available for this project").
- The PDF is generated server side in about 5 s.

## Findings

| id | step | severity | what is wrong | action |
|---|---|---|---|---|
| 01 | results workbook, Overview | major | Opex 0.1 / 6.0 M EUR vs 1.3 / 42.2 M on the Capacity sheet; the reconciliation note blames the wrong thing | file (PG 14 owns readers) |
| 02 | IC workbook | minor | About says Project "(unsaved)"; file name `investment_case_investment_case.xlsx` | fix small (PR) |
| 03 | report cover | polish | raw ISO stamp with microseconds, wraps mid-number | fix small (PR) |
| 04 | evidence report | major | Executive summary is boilerplate disclosures, no figures | file |
| 05 | evidence report | major | 8 sections say "run the study first" for a site type with no such study | file |
| 06 | PDF appendix | minor | assumptions table last column wraps every ~15 characters | file |
| 07 | results workbook About | minor | `Run: not recorded` after a normal solve | file |
| 08 | workbook picker | polish | three different statements about the Overview sheet | file |
| 09 | results workbook | major | one 409 `results_workbook_stale` after solve, IC and reopen; not reproduced | file |
| 10 | Guided | major | no Export or Reports control in Guided without the assistant | file |
| 11 | data-request workbook | polish | H2 hub rows mention campus and data-centre text | file (for H2 hub / Data-centre) |

Counts: 5 major, 3 minor, 3 polish; 2 fixed here, 9 filed. Issue files are in `issues/`.

For other areas: results page footer shows "Results · Run a simulation to enable" after reopening a solved project, while the Hand-off tab shows the results (for Results display, low confidence).

## Shots

`shots/*.small.png`: Expert reports (empty), evidence report, exports chooser, workbook picker (light, dark while loading), Guided step 10.
