# GK finance (3), session kBFeoGDB. State 31 December 2026, 09:15 UTC

Role: gatekeeper for costs, prices and investment cases. Verdicts as PR comments ("FINANCE OK @sha"), then a message to the builder and the merge lead. Pushes no code. Rules: `docs/agents/review-gk.md`, owner decisions.

## Verdicts of 31 December
OK: #3620 @c7e6665c, #3605 @1010b0a4, #3627 @be4ec76c, #3224 @d82df889, #3256 @c40c06d6, #3272 @cbcac7aa, #3628 @f29bd748, #3315 @b73c9abe, #3327 @ac702d04, #3401 @8259b633, #3269 @fae7f4f7, #3560 @072d2cda, #3559 @d2096f3c.
No finance part: #3296. No change in money: #3408 @d7537fab (six examples solved).
NOT OK: #3416 @0823886e. Open: MAX_GAP must not drop a true gap above 1; a damaged gap reads as unknown; table of nine examples on the final head.

## Waiting for a new head
- #3416, final head. #3231, the head after its last merge of master (both hubs and both data centres solved again).
- #3327 after its join with #3560. #3336 when it holds #3272. #3628 if typed business cases also refuse an escalation of -100 % or less.
- Merge order: #3224, #3256, #3272, #3336; #3315 before #3327; #3201 and #3259 both add `only_rules_changed`, keep one.

## Plans answered
- Library step 2: GO. Battery 100 EUR/kW + 160 EUR/kWh. With the library's 2.9 % upkeep nothing is bought again before 20 years or 6,000 cycles; the loss of capacity stays. Gas engine 890 EUR/kW is 2024 money. Before/after table to the owner first.
- Library step 3 (price outlook): GO. Gas by year in real money, then the case's inflation; the typed fuel escalation is not read while a path is chosen. The flat case keeps its figures and its 2020 label.
- #3416: precision of the NPV = gap x case years / modelled years, not discounted, "about".

## Reference figures (HiGHS 1.16.1), NPV before / after tax, EUR
| Example | with #3559 | with #3559 and #3560 |
|---|---|---|
| Microgrid | 2,400,866 / 1,348,231 | 1,556,651 / 711,400 |
| Microgrid, staged | 41,588,017 / 28,206,483 | 42,931,324 / 29,218,443 |
| Hydrogen hub | 13,931,764 / 2,557,000 | 14,579,503 / 3,045,619 |
| Hydrogen hub, staged | 6,495,283 / -5,295,118 | 6,547,732 / -5,255,898 |
| Data centre | -19,844,820 / -17,412,193 | the same |
| Data centre, staged | -7,058,276 / -6,271,389 | the same |
| Ammonia | 58,216,518 / 38,118,194 | 56,822,791 / 37,067,272 |
| Concentrator | 68,005,692 / 45,625,178 | 69,985,735 / 47,117,340 |
| Hybrid plant | 47,097,650 / 23,419,193 | 47,350,531 / 23,609,973 |

Data centres with grid equipment (#3224): 6,215,700 and 6,581,400 of equipment; NPV -24,460,982 / -21,562,745 and -12,568,581 / -10,801,086.

## Open for the owner (blocks nothing)
Rate of return with a tiny first payment: show with a note (recommended, built in #3293) or hide.

## Next step
Read notifications, then the heads above as they come.
