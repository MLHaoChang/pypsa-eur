<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 16 (P11), part 1: plan of the product simulation

Plan for GK A2, 23 December 2026. No product code yet. Contract: `issues/16-p11-products.md` on `claude/reliability-network-spec` @2348f21c36. Read against #3111 @cbb9f3c1, #3136 @17b67e41, #3211 @302a561d and #3120 @a6704f8d. **Measured** = run with the prototype beside this file (`repro/product_dispatch.py`, throwaway), on least-cost plans, 4 cores.

## In short

1. **It works, and it is fast enough.** One simulated year takes 0.35 core-seconds for the hydrogen hub and 4.9 for ammonia with minimum load and start-up (Measured). 2,000 years of ammonia, one period, one end of the failure values: 41 minutes on 4 cores. Load flow of the outage states is not in this figure.
2. **The two known faults are gone.** The window length no longer changes the figure (T1), and outages come from `mc.py`'s own chains (T5).
3. **It agrees with `mc.py`** hour for hour on the same outages, without a store and with one.
4. **Late delivery decides the hydrogen result:** 99.28 % without make-up, 100.00 % with it.
5. **Four choices need your word** (last section). One of them, the capacity of the delivery connection, has no field in the app today.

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

1. Loads by priority, each hour's loss a little cheaper the later it falls. This is what cures T1.
2. Make-up of the oldest missed amount.
3. Stores, filled as early as possible.

Findings from the prototype that the engine has to keep:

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
| 1 | Both modules, chains, common causes, make-up account, contract per period; hydrogen, single and staged | #3111, #3136, #3211 |
| 2 | Range: rare outages, low and high ends, machines without data | PR 1 |
| 3 | Process units (minimum load, start-up, ramp) and bought-in product; ammonia | PR 2 |
| 4 | Several machines in a row, irregular shipments; concentrator | PR 3 |
| 5 | Export with its fixed reference and one physical connection; hybrid plant | PR 2, #3120 |

PR 1 shows its figure nowhere and marks its result as "range of the draws only" until PR 2.

| Template | After part 1 |
|---|---|
| Data centre, microgrid, single and staged | does not apply: no product |
| Hydrogen, single and staged | PR 1 |
| Ammonia, staged | PR 3 |
| Concentrator, staged | PR 4 |
| Hybrid plant | PR 5 |

## Run time of one design

Ammonia, one period: 400 years take about 8 minutes on 4 cores and give about ± 0.06 points at the template's values; 2,000 years take 41 minutes. Three periods at two ends, 2,000 years each: about 4 hours if the other cases cost the same, which I did not measure. If the two ends disagree, `bracket` runs each machine's turn, two more runs per machine. A 48 h window is the proposal: 96 h cost five times as much and changed the ammonia share by 0.001 points.

## What this plan does not settle

- Load flow of the outage states (T7) is not measured; it belongs to the network slices.
- The dispatch ignores prices: it fills stores whenever it can, as `mc.py` does. A plant run for cost holds less in store before an outage, so the real share can be lower.
- The high-end runs are too few to quote.

## Four choices

1. **Capacity of the delivery connection.** The app has no field for it.
   - *Recommended:* an input per product. While it is empty, only production limits make-up, and the result says so. Risk: too good if the pipeline is sized for the contract.
   - Or: while empty, the contract's own peak is the limit. Then a constant contract can never be made up, and hydrogen falls from 100.00 to 99.28 %.
2. **A store near a deadline.** Issue 16 puts the oldest missed amount before the store, but does not say whether stored product may save an amount about to expire.
   - *Recommended:* no. Only spare production makes up, as LATE-DELIVERY-1 says.
   - Or: yes, in the last 24 h, at the price of a lower store for the next outage.
3. **Restart after a loss of feed.** After its own failure a unit waits its minimum down time from the end of the repair, as in `process_loss.py`.
   - *Recommended:* after a loss of electricity or feed, PyPSA's rule: down time counts from the stop. `process_loss.py` counts it from the return of supply, so the two differ by at most the down time per event.
   - Or: from the return of supply in both cases. This is more cautious and needs a rule for "could run again".
4. **Order when not everything can be served.**
   - *Recommended:* electrical loads first, then products by their lost-production value; marked assumed until the user sets it.
   - Or: refuse to run until the user has set an order.
