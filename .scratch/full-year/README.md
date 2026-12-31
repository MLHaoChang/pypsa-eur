# Task 85 PR 1 and task 94: what a full year costs, measured

Master 01dbd662b, 31 December 2026. Stopped unfinished at the owner's wrap-up; "Not run" below says what is missing. Raw figures: `results/*.json`. Harness: `measure_full_year.py` (its first lines say how to run it); `q*.txt`, `case.sh`, `queue.sh`, `watchdog.sh` are the queue as it ran. Ways to make the reliability year cheap: `cheaper-reliability-year.md`.

## How to read the figures

- **Machine:** 4 cores, 15 GB, no swap. Up to six runs shared it, so every time is an upper bound; a user's machine may be faster.
- **"Year"** is the template's week repeated to 8,760 one-hour steps of weight 1 (`year_tiled`). It has no seasons: it measures time and memory, and the result must stay the same as the week's. The concentrator's year is its own builder option (`time_base="year"`), which has seasons and the 300 cut hours of 2027. The hybrid plant is a year already.
- **Plan** is the optimisation (`run_simulation`). **Exact check** is the check of real starts and stops that follows a plan with process units. **Whole run** is the integrated design run (`job.execute`): the site as it is, the reliability search, the grid checks.
- **Cost** in the plan tables is the solver's objective, except in the "three ways" table, which uses the app's cost over the whole horizon (`cost_totals.horizon_system_cost`): the objective of the myopic ways covers other years and can't be compared.

## 1. The plan: week against year

| Template | Hours today | Plan today | Plan on the year | Peak memory, year | Cost today | Cost year | Built: today, year |
|---|---|---|---|---|---|---|---|
| Microgrid | 168 | 3.7 s | 77 s | 1.5 GB | 3,642,289 | 3,633,353 (-0.25 %) | battery 6.0 MW, the same |
| Data centre | 168 | 2.7 s | 12.8 s | 1.3 GB | 48,127,671 | 48,126,949 | gensets 36.67 MW, the same |
| Hydrogen hub | 168 | 2.9 s | 67 s | 1.1 GB | 6,461,640 | 6,432,900 (-0.4 %) | wind 36.8, solar 40.7, fuel cell 10; wind 36.4, solar 40.9, fuel cell 10 |
| Hydrogen hub in stages | 3 x 168 | 10 s | 56 min | 3.2 GB | 119,132,694 | 118,770,000 (-0.3 %) | within 0.5 % in every size |
| Ammonia (old method, see 3) | 3 x 168 | 14 s + check 76 s | 29 min + check 4 min | 3.4 GB | 124,500,486 | 123,654,160 | see 3 |
| Concentrator (old method, see 3) | 3 x 1,030 | 39 s + check 81 s | 46 min + check 3 min | 4.5 GB | 185,374,833 | 191,328,311 (+3.2 %) | see 3 |
| Hybrid plant | 8,760 | 8.5 s | is a year | 0.8 GB | -14,071,778 | - | wind 60, solar 41.7 |
| Data centre in stages | 3 x 168 | 13 s | not run | - | 470,630,806 | - | - |
| Microgrid in stages | 3 x 168 | 30 s | not run | - | 38,462,236 | - | - |
| Own site | 3 x 168 | 12 s | not run | - | 84,026,618 | - | - |

One period on the year costs about a minute. Three periods together on the year cost 30 to 60 minutes and 3 to 4.5 GB. With stand-in seasons (solar down to 35 % in winter, not data) the microgrid's year took 61 s and built a 5.57 MW battery at a cost of 5,024,143: seasons change the result, as PR 3 and 4 expect.

## 2. The whole integrated run

| Run | Site as it is | Reliability search | Grid checks | Whole | Peak memory | Outcome |
|---|---|---|---|---|---|---|
| Microgrid, week | 13 s | 3 h 14 min, 80 of 80 sets | 7 min, 9 checks | 3 h 21 min | 1.4 GB | undecided: 1 diesel unit, 2.0 h/yr short, range 1.2 to 11.6 |
| Data centre, week | 15 s | first pass of 65 sets 77 min; lost after 3 h in the later passes | - | lost (memory) | 1.5 GB | - |
| Data centre, year | 61 s | 61 min, 16 of 70 sets: cut by the run's own 8-hour budget | 32 min, 7 checks | 1 h 34 min | 5.8 GB | undecided: the search was cut |
| Data centre, year, search not cut | 107 s | first pass at 24 of 70 sets after 63 min (about 2.6 min a set), then killed for memory with the run beside it | - | - | 5.3 GB | - |
| Microgrid, year | 289 s | killed for memory in the first timing step, at more than 4 GB | - | - | - | - |

- The search decides the run time, not the plan. Its draws are sized per modelled hour (`reliability.py:48`: a batch is 20,000 draws of a week), so a year is about 52 times the cells per draw.
- The run limits itself: it times the largest set (1,790 s on the data centre's year), and simulates only as many sets as fit into 8 hours (`engine.BUDGET_S`). On the year that was 16 of 70, and the answer reads "undecided". So under 24 hours a year gives today a run that ends but does not answer.
- Progress counts only the first of five passes. On the week the microgrid's first pass took 53 minutes and the four later ones 2 h 20 min more, with no progress shown.
- The integrated run does not make the exact check of starts and stops (`uc_check=False` in `adequacy/sweep.py`).
- "A full year starts with full stores" (`reliability.py`, module text): on a week the store starts as the repeated hours leave it. That changes the reliability figure between week and year and has to be in the old-and-new table of PR 2 to 4.

## 3. Full year and real starts together (mining, ammonia)

On master a plan with process units is solved without starts on a year and on the concentrator's window, then checked with real starts in sampled weeks (4 a period on the year, 2 on the window); on a week it is linearised. PR #3416 plans with real starts everywhere except the full year. "Real starts" below is the on/off solve forced on master (`process_uc="binary"`), with a gap of 0.01 % (week) or 0.1 % (window, year).

| Case | Method | Time | Peak memory | Cost | Exact check | Built |
|---|---|---|---|---|---|---|
| Ammonia, week | linearised (today) | 14 s + check 76 s | 0.65 GB | 124,500,486 | flags 2030: real starts cost 383 % more in that week | solar 13.2 (2035), electrolysers 18.7 + 10.7, H2 store 33.7, NH3 tank 205 |
| Ammonia, week | real starts | 9 min, optimal | 1.9 GB | 126,541,229 (+1.6 %) | is the plan | solar 15.4, electrolysers 17.9 + 12.8, H2 store 71.7, NH3 tank 150 |
| Ammonia, year | without starts + 4 weeks a period checked | 29 min + 4 min | 3.4 GB | 123,654,160 | flags 2027 (+30 to +76 %) and 2030 (+250 %) | solar 12.0, electrolysers 18.8 + 9.9, H2 store 15.3, NH3 tank 243 |
| Ammonia, year | real starts | killed by the kernel after 7 min beside two other runs; needed more than the roughly 5 GB then free | - | - | - | - |
| Concentrator, window (today) | without starts + 2 weeks a period checked | 39 s + 81 s | 0.84 GB | 185,374,833 | not flagged (at most +1.56 %) | PV 40 / 35.1 / 26.2, battery 5.2 (2030) |
| Concentrator, window | real starts | 1 hour limit reached, not proven optimal | 3.8 GB | 186,309,390 (+0.5 %) | is the plan | PV 40 / 34.8 / 26.4, battery 5.4, stockpile extension 2,850 t (2030) |
| Concentrator, year | without starts + 4 weeks a period checked | 46 min + 3 min | 4.5 GB | 191,328,311 | flags 2027: +9.8 % in the week of 15 January, the week with cut hours | PV 40 / 37.1 / 25.9, battery 5.2 |
| Concentrator, year | real starts, 90-minute limit | killed by the kernel after 65 min, with no plan yet | more than 6.8 GB (the last sample), beside a 5.3 GB run | - | - | - |

What the figures say so far:

1. On a week, real starts are cheap for ammonia (9 minutes) and change the build: twice the hydrogen store, a smaller tank. The old method's plan is flagged by its own check there, so the week with real starts is the better week.
2. On the year without starts both sites solve in under an hour, and the check flags both. For ammonia the plan without starts understates the cost of the early years by a third to three and a half times in every checked week. For the concentrator the only flagged week is the one with the cut grid hours, which today's window does not contain: the year finds a real effect the window hides.
3. Whether the year with real starts solves at all is open for both: on this 15 GB machine neither fitted. The concentrator's solve held 6.8 GB after 65 minutes without a plan and was killed with the run beside it; ammonia's was killed after 7 minutes. So here the full year and real starts in one solve exclude each other, as #3416 assumes; a larger machine has to say whether it is memory alone or time too.
4. The way in between (sizes from the year without starts, starts checked in all 52 weeks) is prepared in the harness (`FY_CHECK_WEEKS=all`) and was not run. From the 4-week check it would take about 4 min x 13 = 50 minutes more per site on this machine, and for ammonia it will flag: every sampled week of 2027 and 2030 already does. A check that only flags does not give sizes that hold; the successor needs the step #3416 has for the window ("run the old method's sizes with real starts, keep the cheaper") applied week by week on the year.

## 4. The three ways to plan the years (task 94)

Cost over the whole horizon, by the app's own function.

| Template | Hours | All years together | Myopic | Myopic with look ahead |
|---|---|---|---|---|
| Hydrogen hub in stages | week | 10 s, 0.6 GB, 170.23 M | 18 s, 170.23 M, same build | 30 s, 184.69 M (+8.5 %) |
| Hydrogen hub in stages | year | 56 min, 3.2 GB (horizon cost not recorded; same sizes as myopic) | 5.7 min, 2.0 GB, 169.75 M, same build | 4 weeks: 23 min, 3.0 GB, 184.19 M (+8.5 %); 8 weeks: 30 min, the same result; 12 weeks: 25 min, 3.1 GB, the same result |
| Ammonia | week | 129 s, 176.43 M | 123 s, 185.88 M (+5.4 %) | 131 s, 200.60 M (+13.7 %) |
| Concentrator | window | 149 s, 235.07 M | 130 s, 232.65 M (-1.0 %) | 148 s, 235.77 M (+0.3 %) |
| Data centre in stages, microgrid in stages, own site | week | 15 s, 34 s, 13 s | refused | refused |

- **Refused** on three of six: "island constraints run on the plain solve only; myopic foresight mixes representative future snapshots into the period". Where the site has island constraints, only "all years together" exists today.
- **Sample weeks:** on a week base 4, 8 and 12 give the same result, because each year has only one week to sample. On the year 4, 8 and 12 also gave the same build and cost, which says nothing yet: the measured year is one week repeated, so every sample week is the same. The number of sample weeks can only be chosen on a year with seasons (PR 3 and 4).
- **Differences above 5 % in sizes, with cause:**
  - Hydrogen hub, look ahead: it builds wind, solar and electrolysers already in 2027 (16.4, 23.2, 12.3 MW) which the other ways build from 2030. Cause not established; the look ahead sees later demand in 2027 and builds for it early. Its cost is 8.5 % higher, so on this site it is worse than plain myopic.
  - Ammonia, myopic: no hydrogen store and a tank of 28 against 205; each year is planned alone, so nothing is built for a later year's need. Look ahead: electrolysers of 24.3 MW in 2027 and a tank of 366.
  - Concentrator, myopic: battery 11.8 MW against 5.2 in 2030, PV 40 against 35.1. Its horizon cost is 1.0 % below "all together", which should not be possible for the same model: either the plans differ within the solver's tolerance over a discounted horizon, or the horizon cost and the objective weigh the years differently. Not looked into; first thing to settle before this row is shown to the owner.
- **Time:** on the year, myopic is ten times faster than all together for the hydrogen hub and needs 40 % less memory; look ahead costs half the time of all together.

## Not run

- Whole integrated run: data centre on the week (lost after 3 h), microgrid on the year, every other template; the uncut search on the data centre's year (killed twice for memory by runs beside it, at 18 and at 24 of 70 sets; the first pass alone needs about 3 hours at the measured pace, the four later passes more).
- Year with real starts to an end, for both sites; the check of all 52 weeks; the linearised year (both sites). Master's own text says linearised on 8,760 hours does not finish in the budget; not measured here.
- Year plans of the data centre in stages, the microgrid in stages and the own site; the myopic ways on the year for ammonia and the concentrator; "the long case" of the plan.
- No run had the machine to itself, so no clean single-run time exists.
- No test, no mutant run, no code review: there is no product code in this branch.

## For the successor, first

1. Decide the reliability year before anything else: way 1 of `cheaper-reliability-year.md` (price only the hours around an outage) is the one that can make the year answer inside the 8-hour budget; without it PR 2 gives the concentrator a year whose search is cut.
2. Run the year with real starts for ammonia and for the concentrator, each alone, on a machine with 32 GB or more, and record time, memory and gap. Run nothing beside it: four runs were lost here to the kernel's memory kill.
3. Run `FY_CHECK_WEEKS=all` for both process sites and build the week-by-week repair on top of #3416.
4. Settle the concentrator's -1.0 % in table 4, then send the table to the owner for SOLVE-YEARS-1.
