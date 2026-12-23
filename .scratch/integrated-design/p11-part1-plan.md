<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 16 (P11), part 1: plan of the product simulation

Approved by GK A2, 23 December 2026; the answers and conditions are under Comments, and the text below follows them. Contract: `issues/16-p11-products.md` on `claude/reliability-network-spec` @2348f21c36. Read against #3111 @cbb9f3c1, #3136 @17b67e41, #3211 @302a561d and #3120 @a6704f8d. **Measured** = run with the prototype beside this file (`repro/product_dispatch.py`, throwaway), on least-cost plans, 4 cores.

## In short

1. **It works, and it is fast enough.** One simulated year takes 0.35 core-seconds for the hydrogen hub and 4.9 for ammonia with minimum load and start-up (Measured). 2,000 years of ammonia, one period, one end of the failure values: 41 minutes on 4 cores. Load flow of the outage states is not in this figure.
2. **The two known faults are gone.** The window length no longer changes the figure (T1), and outages come from `mc.py`'s own chains (T5).
3. **It agrees with `mc.py`** hour for hour on the same outages, without a store and with one.
4. **Late delivery decides the hydrogen result:** 99.28 % without make-up, 100.00 % with it.
5. **Four choices are decided** (last section). One of them, the capacity of the delivery connection, has no field in the app today.

## Measured

Share of the contract delivered. The electrolyser, grid connection and fuel cell have the values typed in the template; other machines never fail unless stated.

| Site, period | Years drawn | With make-up | Without | Core-s per year |
|---|---|---|---|---|
| Hydrogen | 240 | 100.000 ± 0.000 % | 99.282 ± 0.104 % (worst 96.41) | 0.35 |
| Hydrogen, staged, 2035 | 20 | 99.971 ± 0.048 % | 99.518 ± 0.295 % (worst 97.77) | 0.90 |
| Ammonia, staged, 2035, 48 h window | 56 | 99.554 ± 0.148 % (worst 96.85) | 97.878 ± 0.274 % (worst 93.70) | 4.89 |
| Concentrator, first period, low failure values | 3 | 100 % | 100 % | 4.5 |
| Concentrator, first period, high failure values | 3 | 100 % | 98.48 ± 2.61 % | 7.5 |
| Hybrid plant, only the connection fails | 8 | does not apply | 99.74 ± 0.27 % of the failure-free 402,837 MWh | 0.01 |

These are method figures: least-cost plans, few draws, and machines without data left as never failing. Ammonia at the high ends of electrolyser, synthesis and hydrogen store falls to roughly 60 to 70 % (7 years in three runs, far too few for a figure); at the low ends it is 99.4 % (6 years, minimum load off).

| Check | Result (Measured) |
|---|---|
| Same outages as `mc.py`, electricity only, 12 draws of 4 weeks | No store and one store: the same short hours in every draw, energy equal to 1e-6 MWh. Two unlike stores: the same energy, up to 1 h fewer in 4 of 12 draws |
| Window 24, 48, 96 h; hydrogen | The same to every printed digit; 48 and 168 h too |
| Window 48 and 96 h; ammonia with minimum load, same 4 years | 99.209 and 99.208 % with make-up, 97.291 and 97.290 % without |
| Size of the "later loss is cheaper" step, 0.01 and 0.1 | The same to every printed digit |
| Hydrogen, 4 years: hours with a loss while the store holds product | 0 |
| Make-up above the electrolyser's spare capacity | 0 hours |
| Missed amount, spare capacity opens after 29 or 31 days | counted; lost |
| Electrolyser out 24 h with a 200 MWh store, by hand 400 MWh | 400, and `process_loss.py` gives 400. With an 8 h restart 600 and 600; without a store 600 and 600; with a store larger than the outage 0 and 0 |
| Stores started full against empty, same outages | Levels meet for good after 126 h (hydrogen), 472 and 853 h (ammonia), 794 and 845 h (hydrogen, staged). One run-in year is enough |
| Minimum load and start-up on against off, ammonia, same 2 years | 99.637 against 99.674 % |

## Interfaces

Two new modules in `services/adequacy/`; no template name in either. Nothing in `mc.py` changes.

```python
# product_dispatch.py: one site, one period, plain arrays; no random numbers, no live network
@dataclass(frozen=True)
class Site: ...                     # machines, stores, process units, contracts, one period
def read_site(n, period, terms) -> Site                       # under the network's lock, copies only
class Dispatch:
    def __init__(self, site, *, window=48, step=24): ...
    def run(self, down: Mapping[str, np.ndarray]) -> Account   # {machine: (H,) out}; hourly delivered, missed, made up, lost

# product_reliability.py: outages, make-up, figures
@dataclass(frozen=True)
class ProductTerms:                 # per product; each value with its source
    bus: str
    make_up_hours: float = 720.0    # LATE-DELIVERY-1
    delivery_limit: float | None = None
def product_reliability(n, terms, *, draws, max_draws, seed, priority=None, groups=(), ends=None,
                        reference=None, stop_event=None, workers=1) -> dict
```

The result holds, per product and period: contract, delivered share with its range, missed, made up and lost amounts, hours below the contract, the worst years, years drawn, machines without failure data, rare outages, and the notes (weather and demand inside the window are taken as known; the assumed values). The site's own electricity shortfall is not returned, so there is no second figure for the load goal (T8). A later mapping to `Product` and `Result` of #3098 is part 2.

## Outages

| Topic | Plan |
|---|---|
| Chains | `mc._unit_chain` for every machine, called, not copied |
| Streams | One per machine, keyed by component and name under each batch's seed, as `mc._pocket_cuts` does for feeders. A machine added to a design changes no other draw. `mc.py`'s own streams go by position, so an inserted connection could shift others; the test against `mc.py` therefore feeds both engines the same paths |
| Common causes | All machines go into `common_cause.mc_inputs` as one fleet, unchanged; events get named streams too |
| One physical connection | Links with the same `physical_connection` share one chain. Different failure values on them are refused with both names |
| Product stores | Drawn as machines: out means nothing in or out, and the content stays |
| Batteries | Reduced by their failure rate, as `mc.py` does today, so the two agree. If `mc.py` starts to draw them, this follows |
| Parks | A park carries its average share out of service on its output, when that rule from the range table is in the app. This plan does not build it |
| Rare outages | `rare_outages.touch_probability` and `MIN_DRAWN` as they are; the extra runs use `with_certain_outage`. The line on the range is chance x the lost amount of that run |
| Low and high ends | `assumed_ranges.bracket` with `ranges` naming the shares. `failing_helps` is false for a machine with a path to the product, true for one without. A machine on both sides, such as a fuel cell fed from the product, asks for every turn (`turn_all`) |
| No data | Named in the result. Part 2 turns that into "not decided" |

## Time

- One draw is a run-in year, the year that counts, and a run-out as long as the make-up period. Every period is its own year.
- A modelled week or window is repeated until it fills the year, by its own weight. Weights that do not add up to a year are refused. So a "worst year" is a real year, not one week times 52.
- Because the week repeats inside one chronology, no store is refilled at each repeat (E4-35).
- Steps other than one hour: outages and store balances use the real step length. Amounts are exact; hours below the contract count by time.

## Dispatch

A linear plan over the window, made again every 24 h and at every outage change. It takes the present outages as lasting. Only the hours up to the next plan are used. In order of value:

1. Loads by priority, each hour's loss a little cheaper the later it falls. This is what cures T1. An hour goes before every later one, whatever the rank (first finding below).
2. Make-up of the oldest missed amount.
3. Stores, filled as early as possible.

Findings that the engine has to keep:

- **Each hour is served before any later one.** With prices alone, a site with a fuel cell held hydrogen back from its contract to turn it into electricity for a later hour, and the loss moved with the window. So an hour with a loss while a store holds something is solved again with that hour first and the earlier losses held.
- **A higher rank has to outweigh what its supply takes from the lower ones,** not only what it could give them. Otherwise "hydrogen before electricity" has no effect.
- **The make-up step per hour has to be larger than the reward for a full store.** Otherwise the store is refilled first and the window length matters again: 98.73 to 98.81 % between 24 and 168 h.
- **Drawing on a product store costs more than a make-up earns,** so late deliveries come from real spare production only.
- **A unit within its minimum running time may still stop when its feed is gone.** As a hard rule the plan has no solution.
- **Levels carried over are rounded down,** never up.
- **Charging runs inside the same plan as every link limit,** so a store never charges beyond its charger or connection (E4-36).

**Minimum load, start-up, minimum running and down time, ramp:** on/off variables from the fields `process_uc` reads. The plan is first solved without the whole-number condition; if every on/off value is whole anyway, that is the exact answer. Only 204 of 14,096 ammonia plans needed more. This made a draw 5 times faster with the same share to 0.001 points.

**Same question, same answer.** Each solve starts cold, so it depends on its inputs only. A plan already solved for the same hour, outages, levels and open amounts is reused. The draws in reverse order give identical results. The memory for reused plans gets a limit.

## Make-up account

- Per product, first in, first out: amount and hour missed. Each amount can come in up to 720 h later, and counts for the period in which it was missed.
- The deadlines inside the window are rows of the plan. A plan therefore never counts on an amount that has expired.
- In each hour: the contract of that hour first, then the oldest missed amount, then the store. The spare capacity of every machine on the way is a limit of the plan itself.
- Amounts missed in the run-in are carried but not counted. Amounts missed in the run-out are not counted either.
- What a store delivers during an outage is in time and never enters the account.
- Bought-in product: what is lost for good, up to the buy-in's capacity, with its cost at the price of the missed hour. It stands beside the share and never in it.

## Tests

Each with a mutant that fails it; the first is written before any other code.

| Test | Mutant |
|---|---|
| Electricity only, same paths: the same short hours as `mc.py`, no store and one | no reward for charging early |
| Two unlike stores: same energy; the difference in hours is reported | discharge loss left out |
| Hydrogen: the same share at 24, 48, 96, 168 h, and with two sizes of the later-loss step | the T1 tie put back; make-up step below the store reward |
| No loss in an hour in which a store could still serve | draining a store made as dear as a loss |
| One electrolyser, one store, by hand; no store; a store larger than the outage gives 100 % and an empty account | stores start empty |
| The same case against `process_loss.py`, with and without restart | restart counted from the start of the outage |
| 1.00 % given, 1.00 % drawn, within its range | outage end rounded up |
| A second connection that is never needed changes no draw | streams by position |
| Import and export of one connection are out in the same hours | one chain per link |
| Day 29 counts, day 31 does not; hour 720 itself counts | limit off by one |
| Make-up never above the spare capacity of any hour, delivery limit included | limit dropped |
| Missed in one period, made up in its run-out: counts for that period | run-out left out |
| Contract per period 10, 18, 25 MW: three shares, none averaged | first contract used for all |
| Charging never above the link's limit | charger limit dropped |
| Minimum load: a unit is off or above it in every hour; the first solve and the whole-number solve agree | minimum load dropped |
| A failed product store keeps its content | content lost |
| Reverse order of draws, 1 and 4 workers: identical | warm start |
| Common cause: the members are out together, their own rates reduced | event ignored |
| An outage too rare to be drawn raises the upper end | line left out |
| Hybrid plant: the reference is one number for every design; a unit that delivers nothing leaves the share unchanged | reference taken from the design |

## Pull requests

Each under about 1,500 lines, reviewed by GK A2, then second pass. No screen text, so no UX review.

| PR | Content | Waits for |
|---|---|---|
| 1a | `product_dispatch.py`: the site, the plan, the make-up account | #3111, #3136, #3211 |
| 1b | `product_reliability.py`: chains, common causes, contract per period, both shares; hydrogen, single and staged | PR 1a |
| 2 | Range: rare outages, losses not yet seen, low and high ends, machines without data; `failing_helps` tested by brute force | PR 1b |
| 3 | Process units (minimum load, start-up, ramp) and bought-in product; ammonia | PR 2 |
| 4 | Several machines in a row, irregular shipments; concentrator | PR 3 |
| 5 | Export with its fixed reference and one physical connection; hybrid plant | PR 2, #3120 |

PR 1b shows its figure nowhere and marks its result as "range of the draws only" until PR 2.

| Template | After part 1 |
|---|---|
| Data centre, microgrid, single and staged | does not apply: no product |
| Hydrogen, single and staged | PR 1b |
| Ammonia, staged | PR 3 |
| Concentrator, staged | PR 4 |
| Hybrid plant | PR 5 |

## Run time of one design

Ammonia, one period: 400 years take about 8 minutes on 4 cores and give about ± 0.06 points at the template's values; 2,000 years take 41 minutes. Three periods at two ends, 2,000 years each: about 4 hours if the other cases cost the same, which I did not measure. If the two ends disagree, `bracket` runs each machine's turn, two more runs per machine. A 48 h window is the proposal: 96 h cost five times as much and changed the ammonia share by 0.001 points.

## What this plan does not settle

- Load flow of the outage states (T7) is not measured; it belongs to the network slices.
- **A longer view of the weather can still help a tight site.** On a test site that misses part of its contract with every machine running, the loss is 7,025, 6,917 and 6,572 MWh at 24, 48 and 96 h: the longer plan fills the store before a lull instead of making up first. The connection raised from 35 to 50 MW, enough with every machine running, still leaves 3,346, 3,295 and 3,153; at 60 MW the three agree. The 48 h figure errs on the side of the loss. The result names a product that is short without any outage, and every template is compared at 48 and 96 h.
- The dispatch ignores prices: it fills stores whenever it can, as `mc.py` does. A plant run for cost holds less in store before an outage, so the real share can be lower.
- The high-end runs are too few to quote.

## Four choices, decided by GK A2

1. **Capacity of the delivery connection:** an input per product. While it is empty, both shares are given. A goal is reached only if it is reached without make-up; otherwise "not decided: enter the capacity of the delivery connection".
2. **A store near a deadline:** stored product never saves an expiring amount.
3. **Restart after a loss of feed:** the down time counts from the return of supply. "Could run again" is the first hour in which the plan, solved without the waiting time, would run the unit at or above its minimum load. If that is too slow: count from the stop, and add the difference (events x down time x contract) to the unfavourable end, by name.
4. **Order when not everything can be served:** electricity first, products last. The result names the assumed order.

## Comments

**GK A2, 23 December 2026, on @ae2723d5: plan GO**, with the four choices above and these conditions:

1. **100.000 ± 0.000 % is not a range.** If no year, or only a few, shows a loss, the lower end needs its own bound for losses not yet seen, such as two machines out together. Until it has one, such a result doesn't reach a goal. PR 2 at the latest, before any figure is shown.
2. **`failing_helps`:** test the path rule by brute force on small random sites. Turn each machine from good to bad alone; where the share rises although the rule says "hurts", the rule is wrong or the machine needs `turn_all`.
3. **Rare outages:** derive the bound for the share, including an outage that begins in the run-in year or whose make-up falls into the run-out.
4. **Window:** compare 48 and 96 h once for every template you hand over, not only for hydrogen and ammonia.
5. **Prices ignored:** stores are fuller here than in a plant run for cost, so the real share can be lower. That is the favourable direction, so the result's note must say it.
6. **Revision:** results carry their own engine revision from PR 1 on.

Streams by name: approved, with a test that a new machine changes no other draw.

**Builder, 23 December 2026: 48 against 96 h with the engine itself, same draws.** Share delivered in time, then with make-up. No failure data stands behind the parks, the connection and the store, so these are method figures.

| Site | Years | 48 h | 96 h |
|---|---|---|---|
| Hydrogen | 40 | 99.2985 / 100.0000 % | 99.2985 / 100.0000 % |
| Hydrogen, staged, 2035 | 30 | 99.6090 / 99.9278 % | 99.6090 / 99.9278 % |

With two unlike batteries the energy agrees with `mc.py`; the short hours are up to 2 fewer in 8 draws of four weeks.

**Builder, 23 December 2026: mutants on the code in `repro/pr1-in-progress.patch`.** Second round, after code without effect was removed and tests were added:

| Module | Mutants | Killed | Timed out | Survived |
|---|---|---|---|---|
| `product_dispatch.py` | 394 | 333 | 6 | 55 |
| `product_reliability.py` | 29 | 23 | 0 | 6 |

14 of the 55 were real gaps. They now have tests, and each of the 14 was run again and is killed. The other 41 and the 6 were judged by reading, not by a further run: they sit on a tolerance or a limit no input meets exactly, only cost time (kept plans, solves that find the same plan), or drop a check that another one repeats.

**Builder, 23 December 2026: proposal for condition 1, losses not yet seen (PR 2). Not yet approved.** Scripts: `repro/unseen_losses.py`, `repro/unseen_losses_rule.py`.

From its first loss on, a year cannot miss more, on average, than a year that begins with every machine out and every store empty. So:

> expected missed share ≤ (chance that a year has a loss) × (missed share of a year begun in that worst state)

The first factor is the Clopper-Pearson upper end of the years with a loss. The second is simulated, once per month of the year, with the upper end of the highest month. It covers any combination of machines, also those never drawn together, without naming them.

Test case: two machines, a loss only while both are out, no store; the true value is known. "Covered" = the unfavourable end includes the true value (97.5 % intended).

| Rate, repair time | Years drawn | Loss years, typical | Usual range alone | Larger of both, always | Larger of both, below 30 loss years |
|---|---|---|---|---|---|
| 0.01, 50 h | 100 | 3 | 77 % | 100 % | 100 % |
| 0.01, 50 h | 400 | 14 | 89 % | 99 % | 99 % |
| 0.01, 200 h | 400 | 3 | 77 % | 100 % | 100 % |
| 0.01, 200 h | 1,000 | 9 | 88 % | 100 % | 100 % |
| 0.03, 50 h | 400 | 106 | 95 % | 100 % | 95 % |

So the usual range is too narrow not only at zero losses but up to about 30 loss years; `MIN_DRAWN` = 10 is too few here (92 % at 400 years in the first case).

Missed in time, year begun in the worst state (36 and 24 runs, mean and highest month): hydrogen 1.5 and 2.5 %; hydrogen, staged, 2035 1.3 and 2.2 %. With 400 years and no loss seen, the bound is 0.92 % × 2.5 % = 0.02 % of the contract. The year count alone would give 0.92 %.

Limits:

- It needs "one more machine out, or less in store, never helps". A machine whose failure helps stays up in the worst state; one that does both needs both turns.
- A machine too rare to be drawn is taken out of the worst state and gets its own line (condition 3). Otherwise its long repair makes the second factor large.
- **With make-up**, "a missed amount that is never made up" is only known at its deadline. There the worst state also owes a full make-up period (720 h of contract), so the bound is wider: about 0.92 % × 10 % = 0.1 % at 400 years, 0.02 % at 2,000.

**GK A2, 23 December 2026, on the proposal @c0db0b66dc: the bound is right, GO with one change.** The switch at 30 loss years fails when a small frequent loss hides a large rare one (their case: 71 % and 45 % held). Instead, split at a level x fixed before the draws (W/50, W = share missed from the worst state): expected missed share ≤ E[min(year's miss, x)] + P(year misses more than x) × W. With make-up: the worst state owes a make-up period, earliest deadline. Too rare to be drawn: a line of its own, chance × missed share of a year begun with everything out. Conditions: say in the code that repairs have no memory; compare weekly starts once; the error of W is part of the 2.5 %, divided by the number of starts; test "never helps" on 200 random states; their cases as tests, each with a mutant.

**Builder, 23 December 2026: built, with one further change that still needs GK A2's approval.** Code: `services/adequacy/product_range.py` in the patch.

1. **Level at W instead of W/50, and Clopper-Pearson on the sum of the capped values** (in units of W) instead of the usual range. Script: `repro/unseen_losses_forms.py`, 4,000 runs per case, 14 cases, W = 2.5 %. Both forms held in at least 99.7 % of runs in every case (97.5 % intended). Median end over the true value:

| Case | Years | Usual range | Split at W/50 | Capped sum at W |
|---|---|---|---|---|
| Small in 1 of 2 years, large in 1 of 1,000 | 400 | 1.1 (holds 71 %) | 17.1 | 6.8 |
| Small every year, large in 1 of 2,000 | 2,000 | 1.0 (83 %) | 12.9 | 2.0 |
| Loss in 1 of 28 years | 400 | 1.6 (89 %) | 13.9 | 7.3 |
| Loss in 1 of 110 years, long | 400 | 2.0 (77 %) | 7.4 | 8.2 |
| 0.7 % missed on average, every year, as hydrogen | 400 | 1.1 (97 %) | 3.6 | 1.3 |

2. **The end of W was too low.** Repairs are skewed, and with 20 runs the usual formula misses the true value 6 to 24 times more often than allowed. It is now at least the end that is exact for exponential repairs (`repro/worst_state_end.py`). A mix with 10 % of repairs five times longer still goes beyond its error (3.3 % instead of 0.6 %).
3. **Weekly against monthly starts, hydrogen:** highest 1.769 against 1.772 %, own error 0.30. Monthly starts stay.
4. **"Never helps":** 200 random states in the tests, no violation for the share delivered in time. In a larger search (400 states) one violation of 1.6 % in what is lost for good, for a product of the lowest rank; the full make-up period that the worst state owes is many times that.
5. **Two faults in the dispatch engine, found by that search and corrected.** The slack of an hour already served was as small as the solver's own error, so some plans had no solution. And HiGHS can end in an error when it goes on from its last solution; it then starts afresh once. The hydrogen figures are the same to every printed digit.

**GK A2, 23 December 2026, on @5e5d87217c: GO for the level at W, with an end that is proven.** For the sum S of the capped values in units of W: Clopper-Pearson for 0 at 1.25 % if S = 0, else for S rounded up at 0.625 %. The proof is in the docstring of `unfavourable_end`. That function takes any yearly values, W and the two errors, so `mc.py` can use it too; its own gap goes to the coordinator as a finding.

**Builder: built.** All 14 cases again, 4,000 runs each; it held in at least 99.9 % of runs in every case. Median end over the true value:

| Case | Years | Split at W/50 | Capped sum at W | With the proof |
|---|---|---|---|---|
| Small in 1 of 2 years, large in 1 of 1,000 | 400 | 17.1 | 6.8 | 7.6 |
| Same, large in 1 of 300 | 100 | 20.5 | 16.8 | 19.8 |
| Small every year, large in 1 of 2,000 | 2,000 | 12.9 | 2.0 | 2.1 |
| Loss in 1 of 28 years | 100 | 24.4 | 23.3 | 27.8 |
| Loss in 1 of 28 years | 400 | 13.9 | 7.3 | 8.1 |
| Loss in 1 of 110 years, long | 400 | 7.4 | 8.2 | 9.6 |
| Nothing or W, W in 1 of 50 | 400 | 2.3 | 2.7 | 2.9 |
| Nothing or W, W in 1 of 3 | 100 | 1.4 | 1.5 | 1.5 |
| Nothing or W, W in 1 of 2,000 | 400 | 25.7 | 47.0 | 47.0 |
| Loss of W on average in 1 of 200 | 400 | 4.5 | 6.7 | 7.1 |
| 0.7 % on average, every year | 60 | 3.6 | 1.9 | 2.0 |
| 0.7 % on average, every year | 400 | 3.6 | 1.3 | 1.4 |
| 0.7 % on average, every year | 2,000 | 3.5 | 1.2 | 1.2 |
| Small every year, W in 1 of 30 | 60 | 10.7 | 4.4 | 4.8 |

- **Hydrogen, 100 years, before the proof's change:** 99.195 % in time, range 98.522 to 99.380 %; with make-up 100.000 %, range 99.241 to 100.000 %. Method figures, as above.
- **"Never helps", the one violation:** 1,658.5 MWh lost for good from the random state, 1,633.2 from the worst one, of 11,038 MWh. The worst state in the range also owes 15,769 MWh. W for what is lost for good is the largest over its own states. This state is a test.
- **Both engine faults** have a test that fails on the old code.
- **Repairs:** the app offers only exponential ones, so there is nothing to refuse; the docstring says what any other would need.

**Builder, 23 December 2026: condition 2, `failing_helps` by brute force.** `repro/failing_helps.py`: 120 random sites, 504 h, extra outages for one machine at a time with all else the same; 3,044 comparisons. The rule (`product_range.effects`): a failure hurts a product when the machine gives to a place that leads to it, and helps when the machine serves another load and what it takes could reach the product without it.

- **A fault found:** two products were made up in no fixed order, because both earned the plan the same. One store outage moved 7 % of a contract from one to the other. Now an amount at its deadline goes first, then the products in the order in which they are served. Sites with one product don't change.
- **After that, 10 of 3,044 comparisons go against the rule,** by up to 0.6 % of the contract, on sites with two loads or more. In the case followed hour by hour it isn't a fault: what the plan puts aside for a later product also covers an outage nobody foresaw. The rule is therefore very good but not strict.
- **Proposal, not yet approved:** at a site with more than one load, every machine on an assumed range gets its turn alone (`turn_all`). At a site with one load the rule decides.

For part 2 (planning lead): when a goal is "not decided" only for want of the delivery connection's capacity, the result names that as the one thing to enter.

**GK A2, 23 December 2026, on @dd68a7002b:** at every site with more than one load, all machines on an assumed range get their turn alone; with one load the rule decides. The note names the limit: each machine alone, not every combination. One more run has all machines at their bad end together. Make-up order agreed (deadline first, then the order of serving, named as assumed); the 7 % case becomes a test.

**Builder: built,** in the patch.

- Every machine, product store and battery with an assumed range runs at both ends. Runs with the same ends are shared between the products, and all runs share their solved plans; only a battery's failures change its size, so those cases plan anew.
- The figures are those with everything at the bad end; the range spans all runs; the figures at the good end stand beside it. Machines without a bad end are named.
- Cost: 2 runs, plus up to 2 for each assumed machine at a site with several loads. The hydrogen hub takes about 6 minutes a run on one core with 100 years, so with 5 assumed machines about an hour per period. Spreading the runs over several cores is still to be built.
- The 7 % case is a test (`test_a_store_outage_moves_no_contract_to_another_product`).

**GK A2, 23 December 2026: drawing years until the goal is decided.**

- The numbers of years are fixed before the first draw (the looks of `lole_verdict.looks`, 500 to 256,000). All years so far count at each look.
- The error is 0.05 divided by the number of looks, at each look. That stricter range is the one shown, never the usual 95 % one.
- Nothing else ends the drawing early. A stop by the user is "not decided", with the range of the last look.
- "Not decided" at the last look names the number of years it would need. A run to confirm a result uses new random numbers.
- Test: the true value lies exactly at the goal, many seeds, at most 5 % wrong decisions.

**Builder, 23 December 2026: built locally, with several cores.** One core and three give the same figures.

| Hydrogen hub, 4 cores | Delivered in time | With make-up | Time |
|---|---|---|---|
| 40 years | 99.299 % (97.838 to 99.784) | 100.000 % (97.655 to 100) | 100 s |
| 400 years | 99.191 % (98.854 to 99.396) | 99.992 % (99.750 to 100) | 162 s |

Each process needs up to 356 MB. The figures only test the method: this network has no outage data for the grid supply, wind, solar and the hydrogen store.

**Pull requests, stacked in this order** (this replaces the section "Pull requests"):

1. Reading the network, #3294. It waits for #3177, which gives links and stores a size per stage. The answers to both reviews are on `claude/product-system-review`.
2. The hourly plan, `claude/product-dispatch`.
3. The range, `claude/product-range`.
4. Draws, result, assumed failure values and several cores; needs #3211.
5. Ammonia, concentrator and hybrid plant; the last needs #3120.

The patch in `repro/` is an older state of the code; the pull requests replace it.
