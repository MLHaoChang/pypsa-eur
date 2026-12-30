## Changes proposed in this Pull Request

The value that equipment still has at the end of a study is now calculated the way the sizing does it (END-VALUE-1).

- **Rate and prices:** the remaining years are valued at the real rate, and the cost is raised to the prices of the last study year. Until now it was the nominal rate on the first purchase in the prices of the first year, which undervalued equipment with a long life.
- **Beside it, always:** the NPV without any end value. It stands next to the NPV in Results, on the hub cards, in the study report, in the Excel workbook and in what the assistant reads.
- An investment case without a stated inflation says that the inflation is missing. It no longer takes 0 for this value.
- An investment case stored before this change keeps its old figure until it is run again, and then shows both.
- The cost of electricity (LCOE) and of storage (LCOS) credit the same end value, so they fall a little.

### The nine examples (million EUR, 7 % WACC as shipped)

| | NPV before tax, before → after | Without end value | NPV after tax, before → after | Without end value | IRR after tax |
| --- | --- | --- | --- | --- | --- |
| Hybrid plant | 43.93 → 47.10 | 36.32 | 21.03 → 23.42 | 15.29 | 8.7 → 8.9 % |
| Hydrogen hub | 9.15 → 13.93 | -12.09 | -1.05 → 2.56 | -17.07 | 6.8 → 7.4 % |
| Concentrator | 64.61 → 68.01 | 50.09 | 43.06 → 45.63 | 32.10 | 18.2 → 18.5 % |
| Staged microgrid | 40.28 → 41.75 | 32.49 | 27.24 → 28.34 | 21.35 | 17.4 → 17.6 % |
| Microgrid | 4.01 → 4.14 | 3.08 | 2.44 → 2.54 | 1.74 | 11.7 → 11.8 % |
| Staged data centre | -7.57 → -7.06 | -10.80 | -6.65 → -6.27 | -9.10 | -3.6 → -2.5 % |
| Data centre | -20.92 → -19.84 | -25.90 | -18.23 → -17.41 | -21.98 | -4.3 → -3.1 % |
| Staged hydrogen hub | 0.31 → 6.50 | -33.08 | -9.96 → -5.30 | -35.16 | 5.6 → 6.3 % |
| Ammonia | 55.57 → 58.22 | 41.31 | 36.12 → 38.12 | 25.36 | 16.2 → 16.4 % |

LCOE (real), EUR/MWh: hybrid plant 59.03 → 58.41, concentrator 60.83 → 58.49. LCOS (real), EUR/MWh: staged microgrid 79.90 → 78.72, microgrid 72.25 → 70.99.

Plan costs and sizes are the same on both sides. **The hydrogen hub's NPV after tax changes sign**, from -1.05 to 2.56, and without an end value both hubs are far below 0. Most of their value then lies after the study's last year, which is why the second figure always stands beside the first.

Measured in the app on 30 December: master 73d9cac8 (HiGHS 1.16.1) against this branch with that master.

## Evidence

- **Before:** one NPV, with the end value at the nominal rate. **After:** both figures: `.scratch/claude-real-rate-1/shots/npv-guided-light.small.png`, `npv-expert-dark.small.png`.
- Hand calculations of the end value, a later purchase, an asset with its own rate, real money and a missing inflation: `test_finance_terminal_remaining_life.py`.
- The data centre's NPV after tax was worked out apart from the app: -17,412,192.89 against -17,412,192.87.
- Backend: BACKEND
- All frontend tests: 14,605 passed.
- Mutants on the changed lines of six finance modules: two survive, both without effect. `money_year.py`: `<=` for `<` at an infinite rate. `engine.py`: the inner run without an end value never needs the second condition.

## Merge danger

**Door:** two-way. **Blast radius:** the NPV, IRR, LCOE and LCOS of every investment case that is run again.

Not in here:
- The hydrogen hub's fuel cell will be bought (HUB-FC-1). That moves both hubs; they are measured again afterwards.
- #3416 (real starts and stops, paused) moves ammonia and the concentrator. Whichever lands second measures these two again.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (Written by Claude Code.)

Session: session_01G7qCumJauB8SHUCiqkYBko

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCumJauB8SHUCiqkYBko
