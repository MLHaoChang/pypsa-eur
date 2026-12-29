## Changes proposed in this Pull Request

The value that equipment still has at the end of a study is now calculated the way the sizing does it (END-VALUE-1).

- **Rate and prices:** the remaining years are valued at the real rate, and the cost is raised to the prices of the last study year. Until now it was the nominal rate on the first purchase in the prices of the first year, which undervalued equipment with a long life.
- **Beside it, always:** the NPV without any end value. It stands next to the NPV in Results, on the hub cards, in the study report, in the Excel workbook and in what the assistant reads.
- An investment case without a stated inflation says that the inflation is missing. It no longer takes 0 for this value.
- An investment case stored before this change keeps its old figure until it is run again, and then shows both.

### The nine examples (million EUR, 7 % WACC as shipped)

| | NPV before tax, old → new | Without end value | NPV after tax, old → new | Without end value |
| --- | --- | --- | --- | --- |
| Hybrid plant | 55.78 → 58.65 | 48.89 | 31.08 → 33.25 | 25.88 |
| Hydrogen hub | 9.13 → 13.91 | -12.11 | -1.07 → 2.54 | -17.09 |
| Concentrator | 64.62 → 68.01 | 50.09 | 43.07 → 45.63 | 32.11 |
| Staged microgrid | 40.46 → 41.82 | 33.03 | 27.42 → 28.45 | 21.82 |
| Microgrid | 4.01 → 4.14 | 3.08 | 2.44 → 2.54 | 1.74 |
| Staged data centre | -7.57 → -7.06 | -10.80 | -6.65 → -6.27 | -9.10 |
| Data centre | -20.92 → -19.84 | -25.90 | -18.23 → -17.41 | -21.98 |
| Staged hydrogen hub | 0.31 → 6.50 | -33.08 | -9.96 → -5.29 | -35.16 |
| Ammonia | 55.51 → 58.15 | 41.24 | 36.08 → 38.07 | 25.31 |

Plan costs and sizes are the same on both sides. **The hydrogen hub's NPV after tax changes sign**, from -1.07 to 2.54, and without an end value both hubs are far below 0. Most of their value then lies after the study's last year, which is why the second figure always stands beside the first.

Measured in the app on 29 December: master 8f0f1df47 against this branch with that master. The later master 21fe9b3ec changes none of these figures.

## Evidence

- **Before:** one NPV, with the end value at the nominal rate. **After:** both figures: `.scratch/claude-real-rate-1/shots/npv-guided-light.small.png`, `npv-expert-dark.small.png`.
- Hand calculations of the end value, a later purchase, an asset with its own rate, real money and a missing inflation: `test_finance_terminal_remaining_life.py`.
- The data centre's NPV after tax was worked out apart from the app: -17,412,192.89 against -17,412,192.87.
- Finance tests of the backend on this branch with master 8f0f1df47: 4,040 passed, 1 skipped.
- All frontend tests on this branch with master 21fe9b3ec: 14,434 passed.
- Mutants on the changed lines of six finance modules: two survive, both without effect. `money_year.py`: `<=` for `<` at an infinite rate. `engine.py`: the inner run without an end value never needs the second condition.

## Merge danger

**Door:** two-way. **Blast radius:** the NPV, IRR and payback of every investment case that is run again.

Not in here:
- The hydrogen hub's fuel cell will be bought (HUB-FC-1). That moves both hubs; they are measured again afterwards.
- #3416 (real starts and stops) moves ammonia and the concentrator. Whichever lands second measures these two again.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (Written by Claude Code.)

Session: session_01G7qCumJauB8SHUCiqkYBko

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCumJauB8SHUCiqkYBko
