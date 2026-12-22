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

## Plan (22 December). Built, but not merged before the owner's answer

**Rule.** The investment sits at the end of the year before operation starts, and NPV is valued there. Closing in the start year then gives the same axis as closing in the December before.

**Changes.**

1. `timeline.py`: the first point of the axis is the earlier of the closing year and the year before operation starts. With one share of spending ([1.0]) this is one construction year, a case the engine already has. Debt is then drawn on that point and first repaid a year later; no new formula.
2. The typed closing date stays as it is for everything that reads the date itself: the tax pack's version, tax rules, the inputs shown.
3. Later stages and their grid equipment with lead time 0 (`cashflow.py:312`, `replacements.py:147` and `413`): paid on the point before their start year. Prices still grow to the year of purchase, which is the start year.
4. The flag `first_service_at_draw_point` can no longer occur and goes, with its text on screen.
5. A new note `close_in_start_year`: "The investment is placed at the end of <year>, one year before the first full year of income. NPV is valued there."
6. A start later than 1 January still counts a full first year. A note says so: `cod_mid_year_counts_full:<date>`.

**What moves.** Only cases that close in the start year, or with lead time 0. For the finding's case, NPV falls by about one year of discounting on the income. The years shown start one year earlier.

**To check while building.** Everything that reads the first point as "the closing year": the real LCOE's money year (E5-19, built by another session), incentive years, the first tax year, the workbook's year row, the business case's axis.

**Tests, red first.** The finding's case with the close on 1 January, 30 June and on 31 December of the year before: the same NPV, IRR, LCOE and payback. Lead time 0 against 1 with no price growth: the same figures. With debt; with a loss in the first tax year; the typed date still picks the tax pack. The SAM cases have one construction year and must not move.

**Stored cases.** These cases read out of date through the rule `investment_year` (mechanism in E5-08's plan); all others keep their key.

## Finance ruling (22 December), over the plan where they differ

Approved for building after the owner's answer; 17 384 586 EUR confirmed by hand. Take the start year from the network. Include `study_chain/lifecycle_cost.py:752`. The lead-time rule applies only to cases with later stages.
