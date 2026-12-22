<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-12 · A · Closing in the year operation starts gives the project a year for free

Status: needs-triage

**Wrong.** The case works in whole years, with each payment at the end of its year. When the financial close falls in the year operation starts, the investment and the first year of income both land on year 0 and neither is discounted (`services/finance/timeline.py:5`, `28`). The investment is then in effect paid a year after it was spent. Moving the close by one day, from 31 December 2029 to 1 January 2030, with operation from 1 January 2030:

| Case (all investment in one payment) | NPV, close 31 Dec 2029 | NPV, close 1 Jan 2030 | IRR | Payback |
|---|---|---|---|---|
| `eh_ipp_hybrid` | 17 384 586 | 27 586 236 | 8.33 → 9.32 % | 12.1 → 11.1 years |
| `eh_microgrid` | 1 653 691 | 2 281 778 | 10.34 → 12.50 % | 6.9 → 5.9 years |

The nominal LCOE of the IPP falls from 89.10 to 84.19 EUR/MWh. No flag or note appears.

**Routes.** (1) The engine against itself, one day apart (`e5-scripts/cod.py`). (2) Each payment discounted on its own date, as a spreadsheet's XNPV does: investment on 1 January 2030, yearly cash on 31 December (`e5-scripts/xnpv.py`). This gives 17 342 503 EUR and 8.32 % for the IPP, 1 652 233 EUR and 10.34 % for the microgrid: the 2029 column, not the 2030 one.

**Known in part.** `docs/superpowers/plans/2026-09-30-edge-investment-case-p4.md:487` records the convention ("a year earlier than SAM's layout; the report states it"). The report does not state it. Only the debt part raises a flag (`first_service_at_draw_point`), and only with debt. If the convention is kept, this is a missing note, not a wrong figure.

The shipped templates close one or more years before operation, so their figures are right.

**Who meets it.**

- A Guided study sets the close one year before the modelled year (`services/study/library.py:566`), so it does not meet it. The shipped templates do not either.
- In Expert the close and the start date are free fields. Typing the same year for both is accepted without a word. This is the ordinary entry for a project that is bought and started within one year.

**Where else the same rule acts.**

- Later stages: with "stage lead time" 0 a stage's investment and its first income fall on the same point, the same free year (`services/finance/cashflow.py:312`). The default is 1, which is right.
- Grid equipment for a later stage follows the same lead time (`services/finance/replacements.py:147`, `413`).
- Debt: drawn and first repaid on the same point, without construction interest. This is the only place with a flag (`first_service_at_draw_point`).
- Tax: the first write-off and the first tax payment are not discounted.
- LCOE and LCOS: the first year's energy is not discounted.
- The business case adds its own investment on the same axis, so it has the same fault.

**Owner's choice.**
1. (Recommended) Put the investment one year point before the first year of operation whenever both fall in the same year. The figure then no longer jumps on 1 January.
2. Keep the convention and say so beside NPV, IRR, LCOE and payback, on screen, in the report and in the workbook.
3. Refuse a close in the year operation starts.

**Test.** The case above gives the same NPV for both closing dates to within the 0.3 % that exact dates give.
