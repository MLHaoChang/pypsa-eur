# E2E walkthrough: Investment and finance, part 2 - 2026-12-09

Owner decisions: WALK-E2E-1, WALK-FIX-1, UX2-WALK-1; rulings FIN-10 (a) and DC-02 (a) bind it. Real app (API :8000, Vite :5173), dev admin, 1440x900, Playwright, light and dark. Follows `../finance/README.md` (findings 01-14), which did not reach these areas.

## What was walked

1. **Data-centre case** (`eh_datacenter`, from the template form): site location (set in the drawer, as finance 09), Run study (reliability, 35 s), Results, 'Run the investment case' (asked for 'a solved project'; the dispatch solve, 2.7 s, then the case: project NPV -17.78 m, IRR -4.82 %, all equity), the Investment case tab in light and dark, the workbook download, Run sensitivities.
2. **Microgrid case** (`eh_microgrid`): location, Run study (20 s, 'Not certified: 87.6 h/yr'), dispatch solve, investment case (NPV +1.65 m, equity IRR 10.34 %, payback 6.9 years).
3. **Expert finance inputs and the PPA solve** on the IPP (`eh_ipp_hybrid`; the DC and microgrid cases have no PPA): Expert > Commercial & parties > Economics, 'Solve for a PPA price' with a blank contract (two PPAs), the right one (`ppa_wind`, 8 %: 65.30 per MWh), 150 % and 800 %; the Guided state after each save.
4. **Sensitivities** on the IPP: all 10 steps (about 100 s), tornado light and dark. On the DC they do not start (finding 04).
5. **Workbook** (downloaded from 'Export (xlsx)', all 13 sheets read) and **.docx** (evidence-only report from the Reports step, exported and read) for an investment case.

Not walked: chat; the Business case tab beyond what finance 06 covered; the IPP workbook (the DC one shows the same writer); PDF export; a campus-equipment case (the sensitivities refuse those by design). The `.scratch/walkthroughs/e2e-2026-12-09/reports/` folder is not merged yet, so finding 09 may overlap the Reports walk; it is filed for that walk to take or drop. Not re-filed: DC 01 (investment case asks for the solve), DC 02 (stale reliability, ruling DC-02 (a)), microgrid 02/03/04, finance 09 and 12-14, FIN-10 (equity NPV beside the project NPV; the Results files wait for #2409, so no NPV tile was touched). Projects were made through the template form; the dispatch solve for DC and microgrid was started through the app's own API call because the Guided card only offers the reliability run (DC 01).

## Findings

| id | severity | what is wrong | action |
|---|---|---|---|
| 01 | minor | Solved PPA price reads 'not established (solve_ppa_ambiguous_contract)' | fixed in PR |
| 02 | minor | Solved PPA price reads 'not established' when no PPA price was asked for | fixed in PR |
| 03 | minor | Target equity IRR accepts 8 (800 %) and 1.5; headline prints 52,780 per MWh | hint fixed in PR; bound filed (12) |
| 04 | major | Run sensitivities never starts on the data-centre case ('unsaved edits', then 'differs from the open one') | file (needs-triage) |
| 05 | major | After a finance-input edit Guided says 'Out of date. Run again'; the offered button does not clear it | file (needs-triage) |
| 06 | minor | Tornado: Capex +15 % raises the NPV; both capex bars green | file (needs-triage) |
| 07 | minor | Workbook About says 'Project: (unsaved)'; file name repeats the case id | file (ready-for-agent, after #2436/#2443) |
| 08 | minor | Workbook Summary has engine keys, 15-digit floats, 'not_established', raw flag ids | file (needs-triage) |
| 09 | minor | .docx investment section lacks caveats, PPA price, tornado, summary figures; prints 'cost_eur / total' | file (needs-triage; Reports walk) |
| 10 | minor | DC case caveats repeat, 'skipped' chips have no why, IRR shown before its warning | file (needs-triage) |
| 11 | polish | Sensitivities say 'minutes each'; a step takes about 10 s | file (needs-triage) |
| 12 | minor | PPA solve inputs accept a target up to 1000 % and a blank contract with two PPAs | file (ready-for-agent) |
| 13 | polish | Microgrid NPV +1.65 m shown with no word about 'Not certified' | file (needs-triage) |

Counts: 2 major, 9 minor, 2 polish. For PG 14: 05. For GK B: 04, 12. For the Reports walk: 07, 08, 09. Fix PR: 01, 02, 03 (frontend wording and a hint, no engine change). Shots: `shots/*.small.png`.
