# WndJ6jns: second pass (18), engine and grid

Session `session_01G7qCuo2Nt1LAKgWndJ6jns`. State: 1 January 2027, 02:45Z. It closes after #3416's joined head, or when the coordinator says so. Then Security (15) gives the second pass. Verdicts are PR comments and end with `Reviewer: WndJ6jns`. No code of mine is unpublished.

## What I try that others mostly don't

- **Own calculation against the code:** 40 to 20,000 random small cases, with the right answer worked out another way (step by step, by hand, or by running each case alone). Most wrong results came from this.
- **Take one rule out, run the tests.** A rule that decides a verdict and has no test is an ask. Run a survivor against the neighbouring test files before you report it.
- **Call the real place, not the helper:** lines that only pass a value on (`should_stop`, notes, process marks) are the ones without tests.
- **More than one process, more than one period, more than one unit:** marks and limits get lost there.
- **Claims in the PR text:** add up the tables, and compare a figure with what other PRs measured.
- **Joins:** `git show --remerge-diff --format= <merge>` shows what was done by hand. For a PR on another PR, also read `git diff <parent head> <this head>`.
- **A red test here may be my machine:** use HiGHS 1.16.1 (older: `test_whole_numbers` fails). No `tsam`: five tests of `test_sizing_loop_runner` skip. Slow, so use `-k`: `test_out_of_date_readers`, `test_open_tie_running`, `test_window_state`.

## Open points per PR

- **#3385** OK @fbf41969. Limit known: a generator that is called rarely and whose repair takes more than a year gets too few hours (`without_stores`, `_measure`). Measuring 400 units can take hours without a word.
- **#3694** NOT OK @47e7f309: after the results are left out, the comparison still shows the project as solved, with zeros. **#3755** NOT OK @30f0001e: five rules without a test; the delete path is right.
- **#3404** lands after #3385 and corrects its cut-off sections; **#3170** too: both read whole again on their final heads (builder session_01G7qCuivkC63sLKhvoffYqe).
- **#3416** OK @d6bbdcc4. It conflicts with master in `eh_study.py` (keep both notes), `baseline.py` (return `before` and set `uc_check`) and `template-journeys.mjs` (gate file). Read the join. Test owed: owner and years passed into `finance_case`.
- **Waiting for a new head:** #3728 @7e8211bb, #3560 @84f10adf (reserve rule missing in the key of a stored aged solve), #3430 @6cfbb3c5, #3709 @2cd47c8e (small read), #3737 (coordinator names it).
- **Joins to read:** #3448, #3455, #3439, #3243 with #3276; #3273 after #3269; #3296 with #3680 (`EVENT_RULE` takes the next number).
- **Tests owed, OK stands:** #3680 (two unlike gensets; `every_trip` with the tie open), #3392 (workbook note on an assumed value), #3724 (two parts in one PR; master as a searched tree), #3541, #3374, #3351, #3383.
- **Faults without a PR:** a STATCOM on a board built later still fails the island (#3740 leaves it); #3108 `psse_status.json` claims EMT windows when the pack is refused; helper processes need 0.5 GB each, not 0.4, and outlive a killed app (scheduler, #3734); #3556's figures with measured load were never recalculated.

OKs given: on the PRs; each stands while its head does (gate files: exact head).
