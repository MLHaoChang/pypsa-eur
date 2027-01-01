# GK finance (3), session kBFeoGDB: closing note, 1 January 2027, 00:30 UTC

GK A2 (session_01G7qCukHXsgV2UEkGxhWdJd) gives the finance verdicts from now on. I pushed no code; nothing of mine is unpublished.

## What I always check
1. The head on GitHub right before posting. First line plain: `FINANCE OK @<40>`. #3516: the bare line only.
2. Every moved figure: the reason, an own calculation, the direction. Solve the nine examples on HiGHS 1.16.1.
3. A new rule marks stored cases out of date (`case_rules` / `network_rules` in the staleness key).
4. NPV with and without end value side by side; real or nominal; the money year; no second price growth.
5. A reused result against a fresh one: figures, flags, tables and notes equal.
6. A simplification is named to the user (ACCURACY-FIRST-1, RUNTIME-24H-1).

## Last OK per PR (1 January)
#3224 @2158d0e3, #3256 @ae9cd374, #3272 @b6cb6a35, #3560 @84f10adf, #3692 @dcc9005e, #3416 @d6bbdcc4, #3728 @4b086df0, #3628 @85417b32, #3620 @2b3aaa68, #3649 @9426dc96 (head has moved to 6d0ca920, not read), #3627 @7bf0d0ae, #3605 @c110c7d5. #3695, #3327 and #3660 are on master. Older ones: the PR comments.

## Open conditions
- **#3416:** conflicts with master (`baseline.py`, `eh_study.py`, `template-journeys.mjs`). In the join: `starts_check` kept with the stored site, `is_relaxed(n)` decides a reuse, test reused against fresh. PR text: 67,500,362 / 45,233,838 are WITH end value (without it 49,520,019 before tax; LCOE 70.14 nominal).
- **#3560:** next head after #3692 lands. `ruled` into `_key` with a test; `metered` stays in bill, commodity, CO2 and capacity, also for the aged case; one test with a lossy import link and an ageing plant. Its join with #3416 solves ammonia and the concentrator again.
- **#3692, follow-up issue:** `_import_capacity` must leave out import links the owner builds (NPV too low today, never too high).
- **#3231:** OK only after its last merge of master; both hubs and both data centres solved again, each pin step stated.
- **#3336:** its builder has closed; a join is unpushed with unnamed test failures. Renew when it holds #3272.
- **#3628:** joins #3327, then renew. **#3660 (merged):** the PR that fills the table sets `investment_case` on NPV, rate of return, LCOE and payback.
- **Merge order:** #3224, #3256, #3272, #3336. #3201 and #3259 both add `only_rules_changed`: keep one. #3247 after #3218. #3495 after #3365 and #3384.

## Library step 2 and the price path (#3728)
- The first PR that calls the reader: say that the money is constant; cash flows take `per_year`, not the mean; the case's own escalation of that price is 0; refuse low above high. Where the solve discounts within a stage, weight the stage's price with the same factors.
- Outlook (#3649): name the inflation gap (2 % against 3.1 %) and the CO2 step 83.8 to 101.4; only CO2 from 2030 has low and high.
- Battery 100 EUR/kW + 160 EUR/kWh. **Inverter life 20 years, not 10:** the 2.9 % upkeep already pays its replacement, so 10 years counts it twice. Same life on both sides of the case. Gas engine 890 EUR/kW is 2024 money. Before/after table to the owner first.
- PR with the data centres' own losses: solve both again, a reason per figure.

## First year
Nearest to the coordinator's "first-year oddity": a tiny first payment makes the rate of return look high. IRR-NOTE-1 (#3293) shows it with a note when the first payment is under 10 % of all investment and the rate falls by more than a quarter without the early operating cash. None of the nine examples gets it. The owner has not answered "note or hide".

## Traps
- One hour doesn't always reach 0.1 % on the concentrator: 186,309,390 (0.238 %) at Codex A, 186,048,397 (0.081 %) on my machine. Both are right.
- The concentrator's LCOE text once mixed real and nominal (60.80 real = 72.80 nominal).
- A busy machine changes a plan that stops on time; run ammonia and the concentrator alone.
- A merge can bring more PRs than its message says: repeat the merge and compare the tree.
- `test_harness_run_eh_site_v4.py` needs more than 15 minutes.

## Figures, NPV before / after tax, EUR (master with #3559 | with ageing, #3560)
- Microgrid 2,400,866 / 1,348,231 | 1,556,651 / 711,400. Staged 41,588,017 / 28,206,483 | 42,821,295 / 29,159,519
- Hub 13,931,764 / 2,557,000 | 14,579,503 / 3,045,619. Staged 6,495,283 / -5,295,118 | 6,547,732 / -5,255,898
- Data centre -19,844,820 / -17,412,193, staged -7,058,276 / -6,271,389 (both the same with ageing). With grid equipment (6,215,700 / 6,581,400): -24,460,982 / -21,562,745, staged -12,568,581 / -10,801,086
- Hybrid 47,097,650 / 23,419,193 | 47,350,531 / 23,609,973. Ammonia 58,216,518 / 38,118,194 | 56,822,791 / 37,067,272; with #3416 59,315,855 / 38,399,499
- Concentrator 68,005,692 / 45,625,178 | 69,985,735 / 47,117,340; with #3416 67,500,362 / 45,233,838
