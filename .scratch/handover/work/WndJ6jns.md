# WndJ6jns: second pass (18), engine and grid

Session `session_01G7qCuo2Nt1LAKgWndJ6jns`. State: 1 January 2027, 00:25Z. It closes after #3416's joined head and #3385's next head, or when the coordinator says so. Then Security (15) gives the second pass. Verdicts are PR comments and end with `Reviewer: WndJ6jns`. No code of mine is unpublished.

## What I try that others mostly don't

- **Own calculation against the code:** 40 to 20,000 random small cases, with the right answer worked out another way (step by step, by hand, or by running each case alone). Most wrong results came from this.
- **Take one rule out, run the tests.** A rule that decides a verdict and has no test is an ask. Run a survivor against the neighbouring test files before you report it.
- **Call the real place, not the helper:** lines that only pass a value on (`should_stop`, notes, process marks) are the ones without tests.
- **More than one process, more than one period, more than one unit:** marks and limits get lost there.
- **Claims in the PR text:** add up the tables, and compare a figure with what other PRs measured.
- **Joins:** `git show --remerge-diff --format= <merge>` shows what was done by hand. For a PR on another PR, also read `git diff <parent head> <this head>`.
- **A red test here may be my machine:** use HiGHS 1.16.1 (older: `test_whole_numbers` fails). No `tsam`: five tests of `test_sizing_loop_runner` skip. Slow, so use `-k`: `test_out_of_date_readers`, `test_open_tie_running`, `test_window_state`.

## Open points per PR

- **#3385** (generators that fail to start), NOT OK from GK, UX and Security at fe598252; the next head needs a second pass over the whole. Diff from #3677 @c38a0868, less #3301, #3331 and master. My earlier OKs (last b7ff320f) don't count any more. To try:
  - `starts.Run._none_called` (the short way) against the long way, with batteries, shared causes and plants of several units
  - `_struck_before` against a simulation from far back, with repairs longer than the run-up
  - `enough_draws._sharpen_last`: never "reached" where the true hours miss the goal; several seeds near the goal
  - 0 % outage rate with a chance entered; a chance on solar or wind; the periods' draws against the plan's (GK's three asks)
  - tests owed: a pocket keeps its mark `certain` in the first measurement (`mc.py`), and the verdict "missed" while the usual result is open
- **#3404** lands after #3385 and corrects its cut-off sections; **#3170** too: both read whole again on their final heads (builder session_01G7qCuivkC63sLKhvoffYqe).
- **#3416** OK @d6bbdcc4. It conflicts with master in `eh_study.py` (keep both notes), `baseline.py` (return `before` and set `uc_check`) and `template-journeys.mjs` (gate file). Read the join. Test owed: owner and years passed into `finance_case`.
- **Waiting for a new head:** #3728 @7e8211bb, #3560 @84f10adf (reserve rule missing in the key of a stored aged solve), #3430 @6cfbb3c5, #3705 @e2ef8442, #3706 @84e7a917, #3709 @2cd47c8e (small read), #3737 (coordinator names it).
- **Joins to read:** #3448, #3455, #3439, #3243 with #3276; #3273 after #3269; #3296 with #3680 (`EVENT_RULE` takes the next number).
- **Tests owed, OK stands:** #3680 (two unlike gensets; `every_trip` with the tie open), #3392 (workbook note on an assumed value), #3724 (two parts in one PR; master as a searched tree), #3541, #3374, #3351, #3383.
- **Faults without a PR:** a STATCOM on a board built later still fails the island (#3740 leaves it); #3108 `psse_status.json` claims EMT windows when the pack is refused; helper processes need 0.5 GB each, not 0.4, and outlive a killed app (scheduler, #3734); #3556's figures with measured load were never recalculated.

OKs given: on the PRs; each stands while its head does (gate files: exact head).
