# E2E audit: renewables-plus-battery IPP and the investment case, 2026-12-22

Status: PART 1 of the walk. The stages under "Not reached" are not tested; a fresh session continues from here.

Master f11b1555. Real app (API :8000, Vite :5173), dev admin, 1440x900, Playwright, light theme, real solves. One project made from `eh_ipp_hybrid`, site 54.5 N 9.1 E, all other inputs as shipped. Fixes were written after the walk; the live app was not walked again with them.

Repro scripts are stored as `.txt` (drop the suffix to run them); their paths name the scratch folder of this walk.

## Steps with evidence

| stage | what was done | shown | same figure from the API, network or own calculation | result |
|---|---|---|---|---|
| Create, site | Template form, "Open here", coordinates confirmed | step 1 blocker cleared | `PUT site-anchor` 200 | pass; Escape closes the page behind the drawer (17) |
| Guided sections 1, 3, 5 to 9 | Opened and read | import limit 20 MW, PPAs 65 and 50, WACC 7 % | network and config agree | pass with 18; section 5 (Assets) was read while still loading, so it is not checked |
| Capacity expansion | "Run the optimisation", 14 s | Guided net revenue € 4.6 m; Expert -€4.55 M, battery 32.2 MW / 64.5 MWh | objective + constant = -14.2587 + 9.7040 = -4.5547 m; `p_nom_opt` 32.2405 | figures pass; Guided omits the battery (process 04) |
| Investment case | "Run the investment case", 3 s | NPV € 13 m, IRR 7.99 %, equity NPV -€ 11 m, LCOE € 91.2 | payload 12,888,498.92; 0.0798706; -11,189,722.58; 91.2385 | pass; the design itself is questionable (01) |
| Bill, contracts (Expert) | Opened both tabs | 19.6 k; PPA wind -549 k, PV 172 k; export 16 m | own calculation from the network agrees | pass |
| Cash-flow workbook | Exported, opened with openpyxl | 13 sheets, 379 cash-flow lines | equals the payload and the screen | pass; Summary prints engine keys (finance-2 08) |
| Sensitivities | First refused (unsaved edits, says so); saved, run: 10 steps in 137 s | see below | discount-rate steps equal the hand NPV at 8 % and 6 % | arithmetic pass; capex +15 % raises the NPV (01) |

Sensitivity NPVs (M€, base 12.89): PPA price 8.29 / 17.49; capex 28.34 / 16.13; opex 14.91 / 10.87; discount rate 28.39 / -0.16; degradation 16.56 / 9.34 (low / high). Read from the API; the finished tornado chart was not checked against them.

## Hand check of NPV and IRR

`repro/hand_check_npv_irr.py.txt` reads only the exported `CashflowLines` sheet and has its own NPV and bisection code:

| figure | hand | app |
|---|---|---|
| Project NPV at 7 %, after tax | 12,888,498.919 | 12,888,498.919 |
| IRR after tax | 7.98706 % (one root found between -50 % and 100 %) | 7.98706 % |
| IRR before tax | 9.58137 % | 9.58137 % |
| Equity NPV at 9 % | -11,189,722.583 | -11,189,722.583 |

There is no debt in this case, so debt sizing, DSCR and LLCR were not hand-checked.

The cash flows were then rebuilt from the solved network and the inputs (`repro/hand_check_lines.py.txt`, plus arithmetic): capex 128.353 m with 5 % contingency; export 16,453,688.72; wholesale import 33,675.93; network charges 19,592.49; PPA settlement -376,700.26 in 2030 (negative-price hours suspended), and 2031 and 2039 with degradation; fixed O&M 1,530,816; variable O&M 85,895; 2030 tax 1.5716 m at 26.66 %; replacements 13.517 m (2035) and 8.243 m (2039); terminal value 63.63 m. All agree.

## Guided and Expert on the same project

| figure or state | Guided | Expert | agree |
|---|---|---|---|
| Net revenue / LP objective | € 4.6 m | -€4.55 M | yes; Expert's text said Guided leaves out € 9.70 m, which is false for this plant (fixed) |
| Project NPV, IRR, equity NPV | € 13 m, 7.99 % (8.0 % on the tile), -€ 11 m | the same | yes |
| Battery size | not shown | 32.2 MW / 64.5 MWh | no (process 04) |
| Investment case tab | only through its link; a click on it opened Reliability | a normal tab | no (fixed) |
| Out-of-date case after a failed re-run | old figures as current | out of date | no (fixed; component test, not live) |
| Reliability | not offered | not offered | yes |

## Findings

Fixed on this branch, each with a test that failed first:

| what was wrong | severity | found by |
|---|---|---|
| Business case reads current after an edit that puts its investment case out of date | major | review, reproduced |
| Sensitivities: the same, and new steps could be asked for | minor | review, reproduced |
| Business case refused `owner_ambiguous` although the case ran for a named owner | minor | review, reproduced |
| Guided: failed re-run shows old figures as current; an aborted run stamps its time; EUR hardcoded | major | review, reproduced in a component test |
| Guided: a click on the open Investment case tab opens Reliability | minor | walk |
| Guided: "Investment case ›" lands on Participants, on plant and hub projects (finance 01) | minor | walk |
| Expert Summary: false sentence about Guided's figure | minor | walk |
| Capacity expansion: unit costs of the previously open project | minor | review, reproduced in a component test |

Filed: `issues/01` to `20` (5 major, 13 minor, 2 polish). Walk: 01, 17, 18, 19. Code review with a repro script: the others (16 only in part).

Most important: **01**. The battery the template recommends lowers the project's NPV by about € 16 m, because the optimiser and the investment case assume different cell lives, and nothing on screen says so.

Rechecked findings of 2026-12-09: the Status lines of `finance/`, `finance-2/` and `process/` say which were seen in the app and which only read in the code. Not rechecked: finance 13, finance-2 01, 02, 03 and 09.

## Not reached

- Assistant: nothing was tested, live or scripted. The scripted provider (`smoke/stub_openai_endpoint.py`) was registered but no turn was sent. Live turns are allowed under owner decision KEY-1 (the coordinator's correction to the brief arrived after this walk).
- Business case with the IPP preset in the UI, and its P&L (the eight presets were not opened).
- Commercial library in the UI: cost references, price imports.
- Tariff and contract edits, and staleness markers after an edit, in the live app in either mode.
- Scenario comparison in the UI (02 and 11 are from code review).
- Investment report: .docx, HTML and the results workbook.
- Reliability (not offered for this site), grid-code simulation, control, hand-off and specialist packet.
- A case with debt; the PPA solve inputs.
- Charts against their data; dark theme.

## The fixes in the live app (2026-12-22, same day)

Real app, same template and site, solved, case run, then the WACC changed from 7 % to 7.5 % (a real out-of-date case). The failed re-run is a mock: only `status`, `error` and `finished_at` of `GET /results/investment_case` were replaced.

| view | figures | the failed run's error |
|---|---|---|
| Guided results, `guided-landing-failed-rerun` | NPV and IRR read "Out of date", no figure, no run time | "The investment case could not finish. Open it in Expert for the details." |
| Guided Investment case tab, `guided-tab-failed-rerun` | the last case's figures under "Out of date: finance changed since this report was computed" | with its text |
| Expert Investment case tab, `expert-tab-failed-rerun` | the same | with its text |
| Expert Summary, `expert-summary-failed-rerun` | the optimisation's own, which is current; no NPV or IRR there | not shown, NPV and IRR are on the tab |

`guided-landing-current` is the same page before the edit, with the case's own time.

Seen while testing, not fixed: after a commercial edit, a value edit that is then undone leaves the case out of date until the next solve (the kept-run marker clears only when the optimisation's whole verdict is fresh). It errs to "out of date".
