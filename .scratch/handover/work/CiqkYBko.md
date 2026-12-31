# CiqkYBko: builder, end value, real rate, real starts

Session `session_01G7qCumJauB8SHUCiqkYBko`. It ends after this note (coordinator, 31 December 2026). Nothing runs here. Unpushed: nothing worth keeping; one local helper commit (`tmp/real-starts-base`, a merge of two pushed heads made only to compare against) stays behind.

## Done
- **END-VALUE-1:** #3559, head `d2096f3c8b71fd9cccfa491ff079471f19b41541`, on master since 30 December 19:32Z (`c6bab626bb3a7f822549a7735230dee059526549`, batch 79). OK at that head: finance, GK A, UX, second pass, security. Figures of the nine templates: `.scratch/claude-real-rate-1/end-value-pr.md` on master.
- **#3416 real starts:** handed over to VUN6b8zK, see `UVN6b8zK.md`. I hold nothing for it. History: `.scratch/real-starts/status.md` on its branch.

## Open, for "Money, library, prices, sites, values of templates" (session_01G7qCummeaVkKLjxZdT9vfc)

**1. Contingency and construction time in the sizing** (SIZE-CONTINGENCY-1, confirmed by the owner). Branch `claude/wip-first-purchase`, head `4c07b41c9c26a85631dfd48041484bfc6b12abc3`, far behind master, no PR.
- Built with tests, not connected to a solve: `services/solver/first_purchase.py`, `services/finance/money_year.py`, `tests/test_first_purchase.py`.
- Design, rule A and the five remaining steps: `.scratch/claude-real-rate-1/issues/08-contingency-and-timing-in-sizing.md` on that branch.
- It waited for the payment years' money (E5-24), which is on master now. Merging master conflicts in one file, `money_year.py`: both sides added it; start from master's.
- Only the hybrid plant should move (5 % contingency, two payment years; 7.1 % of the purchase). The other eight get exactly 0.

**2. Wording left from #3559**, no figure moves:
- LCOS rows: say which field to fill in when the inflation is missing, as the NPV rows do (`financeModel.ts`, `endValueReasons.json`).
- Equity NPV: the line "Above 0 only because equipment still has value after the last study year." is missing there.
- `terminal_rate_unusable`: the sentence should name the optimisation's discount rate, not "one of the two in Finance inputs".
- With a price missing as well, the investment case's note names only the end value; the second gap shows after the next run (`report.py`, `_project_reasons`).
- One name for "Terminal value" (Finance inputs) and "end value" (results).

`finance/end_value_words.py` and `endValueReasons.json` hold the same sentences; a test keeps them equal. #3560 (E5-21) adds a line under the NPV too: whoever lands second keeps both lines.

**3. Worn batteries store less:** issue 09 in the same folder, needs a decision: the investment case lets earnings fade (#3168, merged), the sizing still uses a new battery's full capacity.

**4. Both hydrogen hubs** measured again after #3231 (HUB-FC-1); their end value moves with the fuel cell's price.

## Open, for "Engines"
- The report's frontier table marks the knee by its place among all points, the index counts solved points only (`services/reports/evidence.py`, `_t_frontier`). Seen in December, not built; check against master first.

## Dropped
- "PR B" (correcting saved projects when opened): OLD-PROJECTS-1, no new repair code.

## Worth knowing
- `tests/qa_*.py` are not part of a pytest run. `python tests/run_qa_drivers.py` (in `pypsa-gui/backend`) runs all 34, about 10 minutes. One held the old rule and turned batch 79 red.
- A rule that moves figures needs an entry in `investment_case_runner.case_rules`. The page compares `assumptions_digest`; a mark in `finance_case._canon` alone does not make a stored case read out of date.
- Check the solver before solver tests: `python -c "import highspy; print(highspy.Highs().version())"` must say 1.16.1. An older session start hook puts 1.14.0 back.
- `test_live_runner_location_gate.py`: 17 failures in one long run order on 30 December, none alone, on master too; cause unknown.

## Scripts (`CiqkYBko/`)
- `investment-case-shots.mjs`: opens a template in the real app, runs it, takes the investment case's pictures with and without inflation. Copy to `pypsa-gui/frontend`, `npm run build`, then `node investment-case-shots.mjs <out> "Industrial Hydrogen Hub"`.
- `end-value-planted-faults.py`: nine planted faults in the end value, all caught on 30 December. Run it in `pypsa-gui/backend` of a clean checkout; it changes files and puts them back.
