## Changes proposed in this Pull Request

E5-19 of the engine check; owner decision REAL-LCOE-1 of 23 December: "money of the base year."

**This branch contains #3146, which merges first.**

The real LCOE and the real storage LCOS said "in money of the base year" but were in the money of the year of financial close, so they were too low by about one year of inflation for each year between the two. Both are now in the money of the base year: in the engine, per storage asset, in the report and in the figures the chat checks. NPV, IRR and the nominal LCOE and LCOS do not change.

The chat's checked real LCOE is a new version, `investment-lcoe/3`, beside `/1` and `/2` (AA-V1-CHANGE-1: a changed formula gets its own version). Answers saved earlier keep the meaning they had.

The check against SAM's published cases multiplies SAM's own figure by the same factor, because SAM states it in the money of year 0.

A stored case with a site connection or value flows reads out of date and is not rewritten. That includes a case in real prices or without inflation, whose figures do not move.

## The nine templates

Solved before (#3146) and after. NPV, IRR, the nominal figures and the solve's total cost are identical in all nine. The real figures that move, per MWh:

| Template | Real LCOE before | after | Real storage LCOS before | after |
|---|---|---|---|---|
| eh_ipp_hybrid | 71.86 | 74.76 | 128.07 | 133.25 |
| eh_concentrator_staged | 64.56 | 65.85 | none | none |
| eh_microgrid | not established | not established | 73.75 | 75.22 |
| eh_microgrid_staged | not established | not established | 76.27 | 77.80 |

The other five have neither figure. The hybrid moves by two years of inflation, the others by one.

The templates were solved before the sizing change of #3116 reached master, before and after on the same base.

## Tests

New: `test_finance_real_money_year.py` (base year before, at and after financial close; per storage asset and in total), and in `test_investment_assurance.py` that the earlier checked versions keep their meaning. All 152 backend test files that touch the checked figures pass locally, and so do the finance files. The eight faults put in on purpose were all caught.

## Checklist

- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/`.
- [x] AI-generated content is marked.

Session: session_01G7qCuk1cuLb7ZqLowbYGKD

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCuk1cuLb7ZqLowbYGKD
