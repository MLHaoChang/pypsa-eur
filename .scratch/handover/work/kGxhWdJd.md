# GK A2 (14): state note

Session `session_01G7qCukHXsgV2UEkGxhWdJd`. Engine gatekeeper: reliability, loops, optimisation. Reviews plans and PRs, posts verdicts, pushes no code. State: 31 Dec 2026, 07:57Z.

## Queue, in order
1. **#3295** (failure data, builder ...TxntsGc). Read at 290baf4841f07f7e607045dd4359ed8b4dbbf807: own commits and hand edits of the joins are right. The battery gate equals master's in 18,000 random calls, with and without the order by power. 77 test files: 76 pass; `test_eh_front_stage.py::test_a_study_without_front_is_masters` has to pin two "not counted" sentences. Builder pushes that fix; read only that diff, then OK. **Not on GitHub yet.**
2. **#3314, #3328, #3331** (...GRNU): read and right at 8598e353, 879fdc18, 49f0acfb, **not posted**: new heads come once #3295 is in.
3. Renewals after that: #3473, then #3385 #3404 (new heads with other failed starts, don't read the old ones), then #3497; #3231, #3352 if they move.
4. New PRs of the plans below.

## Posted on 31 Dec (all "own changes only", CI not checked)
#3556 @45a68b63, #3605 @4fa1660c, #3606 @d72399c1, #3607 @62ee4318, #3608 @624492bf, #3613 @876623d5.

## Plans with GO, and the conditions to check at the PR
- **#3385 failed starts:** come on top of the stated outage rate (replaces: rate stays the total). With assumed data the repair after a failed start is the shorter of 37.3 h and the set's own. An entered chance counts in both runs; 0.94 % assumed and "poorly maintained" 1.65 % go with 1.88 % in the high run. Number of starts a year is named. The table marks templates missed at 0.94 % but not at 0.13 %: to the owner first. Calendar hand cases, lost share of an outage: 1 set for 1: 4.02 % (24 h), 3.71 % (72 h); 2 sets, 1 needed: 0.156 and 0.142 %.
- **Second PR after it:** 1,100 h until failure counts only while a set runs. Same cases: 1.90 and 2.49 %; 0.035 and 0.049 %; 4 sets, 3 needed, 24 h: 0.069 %.
- **Issue 53, loops judge every stage (...KKejDsvN):** base is #3317 after it holds #3295. Per stage the worse word of the two ends, not `stages_at_both_ends`. `out_of_reach` per stage. The search steps by the worst stage. Test 5 years at 5 h and 15 years at 1 h, goal 4: not met. Text that one margin for all stages need not be cheapest.
- **Task 83, planned stops (...3nW2):** three PRs: simulation and names; plan mask in all solve paths at once; restart time. The mask belongs to the positions of the laid-out year, so repeated weeks work: week with weight 52, stop of 240 h, 100 t/h = 24,000 t. A window marks results out of date. What isn't counted never reads "reached".
- **Task 87, needs from counts (...EjDwVqP):** one load per call; queue run again from December until it repeats, refused above places x hours; fractions carried forward; kWh/km at the plug; in-hour peak grows with growth.
- **Task 92, US minimum bill (...SoSBt6):** only items with one window over all hours; kVA through the power factor; tiers and ratchet tests engine against LP; split between members by that month's own peak, flagged; no battery built for a peak below the minimum.
- **Task 76 step 2, library (...jxZdT9vfc):** hand test upkeep 2.9 %: 21.46 EUR/kW a at 4 h, 12.18 at 2 h; wind 20.93 EUR/kW a and 2.481 EUR/MWh; gas engine 8.4 EUR/MWh on top of fuel, once in the case; missing US row falls back to the worldwide one only in the same currency. Owner table before anything moves. F3 and F4 need their own plan.
- **Task 80, nearest store first (...f763A2hNvd):** last store worth 1.0, each earlier 0.01 less; content moves on only if the earlier store reaches no load without the later one's bus. Hand case 300 t. Hub stays at 99.299 %.
- **E4-23 site network (...FCnWjQ), after #3497:** losses in step 1; most load, then most energy left; ring needs reactance flows; one state function with `.scratch/reliability-network` issue 02; above 24 h "not decided".
- **Shapes 09 (...nKQeaV):** undo compares everything it overwrites, also `meta["asset_params"]`; field-by-field test on every template that can take a design; refused while a run works. **Shapes 08 (...ThY9J):** steps coarser than the data but below 6 days take the single value today; `change_step` averages; figure that moves goes to the table.
- **Checks 2 to 5 (...eq1hCR):** weak_flexible split by p_nom (30 MW at 0.5 + 10 at 1 = 25 MW); backup proof per period (10 MW in service: 9 MW flat 4 h passes, 12,5,5,5 fails by 2 MW); recording gap; E3 order fail, unknown, pass.
- **Transformer follow-up (...TxntsGc), after #3295 and #3473:** good end 1 in 30 years x 120 h, bad end 0.0283 x 3,311 h decides, 18.1 h only shown; with a spare never worse than without (tests 192, 300, 2,000 h). Both data centres stay "missed".
- **Fuel tank, E4-43 part 2 (...zTibC8):** check whether the tank can run empty with delivery within 72 h, tell the coordinator before an OK. 24 h hand case: 363 h a year (72 h delivery), 819 (96 h), within 5 %.
- **Views task 06 (...ATLge):** `per` is not a unit's capacity; compare at 0, 1, 120, 121 and 1,000 units.

## Findings not on GitHub
- `adequacy.demand.lp_demand_frame` takes about 75 s for 2,000 loads on three stages of 8,760 h (measured by the builder of #3608, not by me). The engine calls it.
- Two stretches of a year repeated alone (season gap, #3450): the study should read "not decided". No issue written yet.
- #3450 lacks tests for commit 8bc354e1e5 and for the division by years in `Fleet._yearly`.
- Gas engines with a second fuel, a make-up rule for late product, and backup batteries without price and owner in the business case have no issue yet.

## How I test
One file at a time with HiGHS 1.16.1, the pinned version; an older one gives other degenerate results. Before an OK: every test file the PR changes, a comparison of test names with master, and a clean trial merge.

## Files only I should change
None in the repository.
