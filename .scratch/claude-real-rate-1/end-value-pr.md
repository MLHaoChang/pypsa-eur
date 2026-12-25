## Changes proposed in this Pull Request

The value that equipment still has at the end of a study is now calculated the way the sizing does it (END-VALUE-1).

- **Rate and prices:** the remaining years are valued at the real rate, and the cost is raised to the prices of the last study year. Until now it was the nominal rate on the first purchase in the prices of the first year, which undervalued equipment with a long life.
- **Beside it, always:** the NPV without any end value. It stands next to the NPV in Results, on the hub cards, in the study report, in the Excel workbook and in what the assistant reads.
- An investment case without a stated inflation says that the inflation is missing. It no longer takes 0 for this value.
- An investment case stored before this change keeps its old figure until it is run again, and then shows both.

### The nine examples (million EUR; sizes do not change)

| | NPV before tax, old → new | Without end value | NPV after tax, old → new | Without end value |
| --- | --- | --- | --- | --- |
| Hybrid plant | 53.10 → 55.78 | 46.02 | 28.75 → 30.77 | 23.40 |
| Hydrogen hub | 7.99 → 12.38 | -13.63 | -2.08 → 1.24 | -18.39 |
| Concentrator | 64.92 → 68.23 | 50.30 | 43.26 → 45.75 | 32.23 |
| Staged microgrid | 40.17 → 41.48 | 32.82 | 27.18 → 28.17 | 21.64 |
| Microgrid | 3.88 → 4.00 | 2.93 | 2.33 → 2.42 | 1.62 |
| Staged data centre | -7.34 → -6.88 | -10.32 | -6.41 → -6.06 | -8.66 |
| Data centre | -20.55 → -19.65 | -25.20 | -17.78 → -17.11 | -21.30 |
| Staged hydrogen hub | 0.31 → 6.50 | -33.08 | -9.96 → -5.29 | -35.16 |
| Ammonia | 55.51 → 58.11 | 41.20 | 36.07 → 38.03 | 25.28 |

**The hydrogen hub's NPV after tax changes sign**, from -2.08 to 1.24, and without an end value both hubs are far below 0. Most of their value then lies after the study's last year, which is why the second figure always stands beside the first.

The figures come from the app itself (`.scratch/claude-real-rate-1/table/measure_end_value.py`) and equal those of a prototype written apart from the engine. They were measured on 24 December with #3213's code, before it was merged.

## Evidence

- **Before:** one NPV, with the end value at the nominal rate. **After:** both figures: `.scratch/claude-real-rate-1/shots/npv-guided-light.small.png`, `npv-expert-dark.small.png`.
- Hand calculations of the end value, a later purchase, an asset with its own rate, real money and a missing inflation: `test_finance_terminal_remaining_life.py`.
- Finance tests of the backend on this branch with master f3af7ee1: 3,962 passed, 1 skipped.
- All frontend tests: 14,001 passed.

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
