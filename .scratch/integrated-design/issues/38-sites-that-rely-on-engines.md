<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 38 Sites that rely on engines: measures on offer, records typed in, and the reason in the result

Status: ready-for-agent after issue 37; SECOND-ENGINE-1 decided on 23 December under the night rule (the owner can still reverse it). Plan: `../issue-38-plan.md`, in review. Figures by the planning lead, checked by GK A2 where the text says so
Size: M, two PRs (offer; records and wording)
Review: GK A2, finance gatekeeper, UX
Blocked by: 37, the chosen bad end for engines, code for several engines failing together. Offer: 06

**Goal:** On a site that lives on its own engines the search has something to offer that reaches the goal, and a result that stays open says why and which figure to enter.

**Why:** published records put a diesel or gas engine out of service 0.2 to 12.3 % of the time (`.scratch/assumed-ranges/gensets.md` on `claude/assumed-range-templates`, chosen by GK A2: 12.31 % x 478 h; failed starts are already in it and are not added). At the bad end no design offered today reaches 3 h/yr on the microgrid.

## On the plan of the app, 24 December. This section holds over every design and cost below.

**The tables below compare designs set by hand.** They start neither from the least-cost plan nor from the project's own rules. Solved through the app's routes with each project's settings (prices as in #3275), the start is another one:

| Site | What the least-cost plan buys | What follows |
|---|---|---|
| Data centre, one year | 36.67 MW of engines, only for the off-grid rule (`Island-rocof-block`: 5 MW step, 1 Hz/s, H 1.5 s, cos phi 0.8: 66.67 MW plus one spare of 10; step, rate and H are assumed) | **8 engines are needed anyway; 4 + 2 breaks the rule** (no plan with at most 20 MW new) |
| Data centre, staged | 3.33 / 0.04 / 16.69 MW of engines | one whole engine in 2027, 20 MW in all: 4 + 2 fits, with a little battery |
| Microgrid, one year | battery 7.52 MW / 30.1 MWh, no diesel | fewer diesels needed than below |
| Microgrid, staged | solar 30 MW, battery 15.4 MW, no diesel | the same |

Bad end, h/yr, goal 3; second type = half way between A and B; both boards split; "extra" is over the least-cost plan, without boards and transformer:

| Design | h/yr | Extra |
|---|---|---|
| Data centre, one year, 8 gas engines, two transformers, Germany | **2.7** | EUR 0.18 million a year (plan 48.13) |
| Data centre, staged, 7 gas engines from 2027, two transformers, Germany | **2.0** | 13.5 million, discounted (plan 470.5) |
| The same, **4 + 2** | **1.8** | **6.8 million**, then store and filling (about 1.5), unpriced parts |
| The same, 4 + 1 with its own fuel | 2.85, feeder cables not in it | 2.7 million, then the same extras for one engine |
| Microgrid, one year, 5 / **6** / 7 diesels | 3.05 / **2.1** / 1.3 | 0.26 / 0.39 / 0.52 million a year |
| The same, **3 + 2** | **2.15** | 0.26 million a year, then store, filling, unpriced parts |
| Microgrid, staged, 5 / **6** diesels, worst period | 3.09 / **1.7** | 3.7 / at most 5.5 million, discounted |
| The same, **3 + 2** | **2.7** | 3.7 million, then the same extras |

- **Both batteries fail too, each 1,008 h/yr, all of it down** (GK A2): `../repro/microgrid_batteries.py`. With batteries that never fail 5 diesels would read 2.07.
- **The microgrid rows count a second hospital feeder,** as every microgrid table here. With the one that stands, no engine helps: it is out 5.83 h/yr at the bad end (#3295). Its two bays are in the price of the split hospital board (198,800); the cable is 48,400 to 78,300 EUR per km, 1 km assumed.
- **Full sum over the least-cost plan, EUR million. CHECKED BY FINANCE, 24 December** (rebuilt by hand from prices, rate and factors; the plans were not solved again). "At least": the rebuild of standing boards, and for a second type the store's building, spare parts and service, have no price. **One-year sites are a yearly cost, staged sites a discounted sum over 18 years: never add or compare the two.**

  | Design | Engines, from the solve | Second transformer | Boards, second feeders | Store, filling | **Sum** |
  |---|---|---|---|---|---|
  | Data centre, 8 gas engines, a year | 0.18 | 0.14 | 0.06 | - | **0.38 a year** |
  | Data centre, staged, 7 gas engines | 13.5 | 2.1 | 0.9 | - | **16.4** |
  | The same, 4 + 2 | 6.8 | 2.1 | 0.9 | 1.5 | **11.2** |
  | Microgrid, 6 diesels, a year | 0.39 | - | 0.04 | - | **0.43 a year** |
  | The same, 3 + 2 | 0.26 | - | 0.04 | 0.03 | **0.33 a year** |
  | Microgrid, staged, 6 diesels | 5.5 | - | 0.55 | - | **6.1** |
  | The same, 3 + 2 | 3.7 | - | 0.55 | 0.5 | **4.7** |

  **An engine's own bay is in its price** and is never added (Danish catalogue, guideline p. 14: connection inside the plant's premises is included). Upkeep: gas engines 8.35 EUR/kW a year, diesels 11.28.
  One-off parts on one-year sites: price x 0.0725 (40 years at 4.902 %, 1.5 % upkeep); cables x 0.0626; store and filling x 0.0703. On staged sites the same yearly cost over 18 years, discounted as the solve does (factor 14.15), comes to 1.03 times the price for bays, so the price itself is taken. Bays 69,000 at 33 kV, 40,300 at 11 kV; data centre boards 147,000 + 276,000 + 198,800 + 2 cables of 1 km (137,100 for cooling, 123,700 for offices).
- **Where a second type pays:** staged data centre yes; microgrids perhaps, it saves one diesel; one-year data centre no, as long as the gas supply is good enough. So it is offered, and the search decides by cost.
- **E4-54 (the reliability study leaves the data centre's cooling out of the critical load) doesn't move these hours:** they count a shortfall of any load, cooling included. The figures quoted here before (37.06 h/yr; 18.38 / 32.22 / 27.92; interruptions 0.18 to 0.66 and 1.23 to 3.05) are **withdrawn by their builder**: a test's settings, not the template's.
- **The builder's new run of today's one-year data centre** (the app's own path, master 54f602ad with #3101's data, seed 0; GK A2's own run agrees): 19.34 h/yr (18.09 to 21.79), goal of 3 h missed; interruptions with servers and cooling 0.10 to 0.11 a year (0.05 to 0.94), so "at most one" is reached. Its new gas unit of 36.67 MW counts there as one unit (E4-56). Other settings than the bad end above: not to be compared with it.
- **These plans don't depend on the price of unserved energy:** in the solved files of all four sites no load is left unserved, and engines run at 165 (149 with the new price), 260 for diesels.
- **Prices:** E5-31, not pushed yet: gas engines 633.17 EUR/kW, 8,349 EUR/MW a year, 148.95 EUR/MWh, standing ones too; second type 655 EUR/kW and diesel at 88.2 / 0.46 + 8.01 = 199.7 EUR/MWh. The one-year plan equals the builder's 48.128. By hand: 3.33 MW x (633.17 x 0.0702 + 8.35) EUR/kW = 0.18 million a year (rate 4.902 %, 25 years).
- **So 4 + 2 leaves about EUR 5.2 million** for the store's building, spare parts and service before 7 gas engines are cheaper.
- Checked by GK A2: hours of the one-year data centre, the staged one in 2027, the engine part on the one-year microgrid. Staged microgrid, GK A2's own simulation, 48,000 site-years each, 2027 / 2030 / 2035: 5 diesels 1.92 / 1.99 / 3.04 (± 0.07 to 0.10), 6 diesels 1.33 / 1.29 / 1.70. 3 + 2: A 0.86 / 1.23 / 2.21, half way 1.39 / 1.61 / 2.63 there; here A 0.93 / 1.31 / 2.31, B 1.93 / 2.02 / 3.09, half way 1.43 / 1.67 / 2.70. **All rows are checked. "Half way" is an assumption, so A and B are always shown beside it** (GK A2).
- **Five diesels on the staged microgrid stay at the limit, the sixth clears it.** The tables take all batteries out with the wind section of the board. On different sections they gain nothing (3.01 and 2.94 ± 0.10 in 2035, GK A2); only batteries that no board fault can reach give 2.75.
- Good case (library's normal values): every design above 0.3 to 0.7 h/yr. `../repro/on_the_plan.py`.

## Microgrid at the bad end

12.31 % out, 478 h per repair, several engines failing together at the 95 % end of INL/EXT-21-62940 (p. 387, emergency diesels, fail to run). Both boards in two sections, two hospital feeders, goal 3 h/yr. Whole site, homes included. Calculated: `../repro/engine_measures.py`, 30,000 years; first check, 5 % and nothing shared: 0.31 for the engines, P0 has 0.29.

"Extra cost" is against today's best design (1 added diesel, both boards split, EUR 1,979,400): library prices, 2025 euros, EUR 1,374,500 per 3 MW diesel plus one bay of 40,300 (**the bay is wrong, it is in the price already**: 24 December, above); without a second fuel store, building or fuel.

| Design | Upper end, h/yr | Extra cost, EUR | Reaches 3? |
|---|---|---|---|
| 4 diesels of one kind (today's best) | 16.8 | - | no |
| 5 of one kind | 6.1 | 1.4 million | no |
| 6 of one kind (N+2 per half) | 3.8, first pass | 2.8 million | not decided |
| 7 of one kind | 2.2 | 4.2 million | yes |
| 8 of one kind | 2.0 | 5.7 million | yes |
| **3 existing + 2 of another kind, own fuel store** | **2.3 to 2.5** (two runs) | **1.4 million** + second store | **not decided** (GK A2): too little room for the assumption that the kinds share nothing |
| The same, one fuel store for all | 2.8 | 1.4 million | not decided, the same |
| **3 existing + 3 of another kind, own fuel store** | **0.9** | **2.8 million** + second store | **yes, clearly; offered first** (GK A2) |
| 4 diesels, battery 9 MW / 36 MWh (6 / 24 today) | 9.5 | 2.9 million | no |
| 4 diesels, battery 12 MW / 144 MWh | 3.2 | well over 10 million, not priced | no |
| 4 diesels, sun and wind doubled | 3.8 | 14 million | no |
| The same, battery 9 MW / 36 MWh | 2.6 | 17 million | yes |

- **More of the same engine helps slowly, since they fail together.** With nothing shared, 6 of one kind would give 1.1.
- **What decides between 3 + 3 and 7 of one type (2.2 h/yr) is the price of the second type** (by hand, bays included, before upkeep). Added engines: 7 of one type 5.7 million at 458 EUR/kW.
  - Second type also a diesel at 458: 3 + 3 costs 4.2 million, so its store, filling, building, spare parts and service may cost up to 1.4 million. Store and filling for 7 days of three engines: about 0.7 million.
  - Both at 633: up to 1.9 million.
  - Second type on gas (633) or two fuels (655), first type at 458: 3 + 3 costs 0.2 or 0.4 million **more** already. Break-even 615 EUR/kW, store included.
- **"Another kind" must share no cause:** other maker, controls, start batteries, tank and cooling. That the two kinds then share nothing is an assumption; no record across kinds is known. The result reads "Reached, if the two kinds share no cause of failure", with the share it would still bear. Rough, by a straight line between "nothing shared" and "one kind": 3 + 2 holds up to about a fifth of the sharing within one kind, 3 + 3 up to most of it.
- **The sea cable.** The template has one of 20 MW, open by definition. As a standby it would need no new cable: by hand under 3 h/yr with today's 4 diesels as long as cable and mainland together are out less than about 13 % of the time (about 54 km of cable at 21 h/yr per km, with a mainland that never fails). It changes what the site is meant to be, so it is offered only if the user allows it.
- **Homes cut first.** The hospital alone is at 2.5 with 4 diesels and 0.4 with 3 + 2, if the order of cutting is stated and built. That is a second goal, not a way round the first.
- The engine's repair time matters little: with 48 h instead of 478, 4 diesels give 12.3 and 3 + 2 gives 1.6.

**The site's own records instead.** Upper end for engines of one kind, at 48 h and at 478 h per repair:

| Out of service | 4 diesels | 5 diesels | 6 diesels |
|---|---|---|---|
| 1 % | 1.5 / - | 1.0 / - | - |
| 2 % | 1.9 / - | 1.2 / - | - |
| 3 % | 2.4 / 3.1 | 1.4 / 1.7 | - / 1.4 |
| 5 % | 3.7 / 4.6 | 1.8 / 2.3 | - / 1.6 |
| 7 % | 5.2 / 6.8 | 2.3 / 3.0 | - / 2.2 |

So **no purchase is needed if the records prove about 3 % or less; with one more diesel, about 7 %.** "Prove" means the upper end of the records' own range, not their average. Records of a few engines over a few years have a wide range, so they often will not be enough.

**Checked by GK A2, 23 December.** Its own simulation with the corrected rate of joint failures: 4 diesels, both boards split, 5 % and 48 h 4.2 (here 3.7); 12.31 % and 478 h 19.9 (here 16.8), with the mean shares 13.0 (here 11.5). It used the older 2010 shares; the table of 2020 counts. Its earlier 3.1 and "about 6" are withdrawn: large joint events were counted too rarely.

**How joint failures enter the upper end (GK A2's rule):**

1. First pass: every share at its own 95 % end at once. That is stricter than the 95 % point of all together. A design that holds here, holds.
2. If it misses there and holds at the mean shares: the joint point. One run per share alone gives its effect c_k; failures are rare, so the effects add. Then the 95 % point of R0 + sum(c_k x alpha_k) over random shares from the source's distribution (Dirichlet, total count about 307 for 4 engines). Expect 60 to 75 % of the way from the mean to the first pass.
3. After a joint failure each engine is repaired on its own (NUREG/CR-6890 vol. 2, p. 31). The result names this assumption: with one repair for all, 4 diesels would give 33 instead of 18 h/yr (GK A2).
4. Rate of the events that take k of m engines: m x alpha_k / sum(k x alpha_k) x the failure rate of one engine.

6 of one kind lies between 1.9 (mean) and 3.8 (first pass), so by that rule at about 3.0 to 3.3: not decided until calculated.

## Data centre at the bad end

Gas engines of 10 MW, 4 existing. Load less sun 43 to 50 MW, no battery. **The grid connection gives 40 MW, so at least one engine must always run.** Engines count in four cases: the grid is out (18.4 h/yr, published average); all of them are out while the grid is there; the grid's board section is lost; the engines' section is lost. Both boards in two sections, two feeds for every load, second transformer; `../repro/engine_sections.py`. **Confirmed by GK A2, 23 December,** who found the same two missing lines on its own and gets 3.0 for 7 of one kind, 1.9 for 4 + 3, 2.3 for 8. This table replaces the first table of 23 December, which let the grid carry the whole site and so was too low.

Upper end, h/yr, goal 3, joint failures at the 95 % ends (first pass; in brackets at the mean shares):

| Engines | none beside the grid connection | 1 | 2 | 3 |
|---|---|---|---|---|
| 6 of one kind | 8.4 | 7.4 (5.1) | 7.8 | 7.8 |
| 7 of one kind | 4.8 | 3.5 (2.3) | 3.7 | 4.3 |
| 8 of one kind | 3.9 | 2.3 (1.4) | 2.3 | 2.6 |
| 4 + 2 of another kind | 5.6 | 4.7 | 5.0 | 5.1 |
| **4 + 3 of another kind** | 3.3 | **2.0** (1.9) | 2.2 | 2.8 |
| 4 + 4 of another kind | 2.7 | 1.2 | 1.2 | 1.5 |

**The solar plant is lost with the section it hangs on** (P0's finding, 23 December): without sun the load reaches 52.5 MW, and in 27 % of the hours five engines are not enough. The table takes the better section for the plant in each cell: the grid's with none or 1 engine beside it, mostly the engines' with 2 or 3. The hours of both main sections agree with P0's own code within 0.01 (6 engines, coupler included: 1.92, 1.00, 1.35, 1.40). **This table still uses the average of 18.4 h/yr for the grid connection. The final values are in "The grid connection at its bad end" below; they decide.**

- **So the kind matters here too,** not only the number: all engines of one kind out at once is 1.5 of the 3.5 h/yr with 7.
- **Never none beside the grid:** if the engines' section is lost, the 40 MW alone do not carry the site.
- All engines out at once is rare: more years are drawn before 7 of one kind is ever called reached.
- 4 + 3 with 1 beside the grid: grid out 0.92; all out while the grid is there 0.07; grid's section lost 0.29; engines' section lost 0.19; two couplers 0.28; cooling 0.20; faults not cleared 0.09.
- **Feeder cables' outage not counted yet.** Bad end 5.0 h/yr per km plus 0.40 per termination (GK A2, 23 December; normal value 1.95 per km). With two separate feeders per load it is almost nothing.
- Moving breakers of engines that already stand is not priced.
- Not in it: an engine that runs three weeks on end fails more often than its yearly record says; the four cases are added, overlaps left out.
- **A larger grid connection is one more measure,** offered only when the user has typed its cost and the size the operator allows (issue 06, condition 10). Sized for the load without sun and with its losses (52.5 MW, so **53 MW**), and with both transformers or feeders on the grid's section able to carry it, both lines that need an engine beside the grid fall away. By hand, 1 engine beside the grid, solar plant lost with the grid's section: 7 of one kind 0.95 + 0.29 + 0.57 = 1.8, and about 5.9 at the bad end of 97.7 h/yr without a spare; 6 of one kind 2.97 + 0.67 + 0.57 = 4.2, so 6 do not reach the goal even then (GK A2 confirmed 1.7, 2.6 and 4.0 before the sun was taken out).

### The grid connection at its bad end: one transformer, a spare, or two

Final values of GK A2, 23 December (`grid-connection.md` and `110kv-lines.md`, `claude/assumed-range-templates` @4c95e3fc30):

| Case | Without the grid, h/yr |
|---|---|
| One transformer, no spare stated | 97.7 (0.0283 a year x 3,311 h + breaker 4.0) |
| One, spare or agreed delivery time typed by the user | 0.0283 x those hours + 4.0; for 192 h 9.4 |
| Two, each with its own breaker | both by chance 97.7 x 97.7 / 8,760 = 1.1, both from one cause 1.5 |
| Line, per km, on top | overhead 0.17, land cable 0.94, sea cable 21 at 11 to 33 kV, 6.5 at 110 to 132 kV (issue 44); double overhead line, both circuits at once, 0.03 |
| Two cables in one trench | nothing counted anywhere: "reached" is not possible |

**Data centre, upper end in h/yr, goal 3.** Both boards in two sections, engines 12.31 % and 478 h, joint failures at the 95 % ends (in brackets at the mean shares), two draws. Two transformers: on a double line of 5 km. `../repro/grid_transformer.py`; **GK A2's own script gives the same,** its figures in the second line.

| Engines | One, no spare | One, spare in 192 h | **Two transformers** | Two transformers, cost against 6 engines with one, EUR million |
|---|---|---|---|---|
| 4 + 1 | 49 | 7.4 to 7.7 | 3.1 to 3.4 | 4.4 less |
| GK A2 | 49 | 7.6 to 7.7 | 3.2 to 3.3 | |
| 6 of one type | 20 to 21 | 6.0 to 6.2 (3.6) | 4.1 to 4.3 (1.7) | 2.0 more |
| GK A2 | 20 | 6.1 to 6.2 | 4.2 to 4.3 | |
| **4 + 2** | 18 | 3.1 to 3.2 | **1.2 to 1.3** | **at least 2.0 more** |
| GK A2 | 18 | 3.2 | 1.3 | |
| 7 of one type | 7.0 to 7.6 | 2.5 to 3.0 | 1.7 to 2.1 (1.1) | 8.3 more |
| GK A2 | 7.1 to 7.3 | 2.6 to 2.8 | 1.8 to 1.9 | |
| 4 + 3 | 5.9 | 1.5 to 1.6 | 0.7 to 0.8 | at least 8.3 more |
| GK A2 | 6.0 | 1.6 | 0.7 to 0.8 | |
| 8 of one type | 3.8 to 4.0 | 2.1 to 2.4 | 1.7 to 2.0 | 14.6 more |
| 4 + 4 | 2.3 to 2.4 | 1.0 | 0.6 | at least 14.6 more; 12.7 with one transformer |
| GK A2 | 2.3 to 2.4 | 1.0 | 0.6 | |

- **4 + 2 with two transformers carries the goal with room** (GK A2), also with one or two feeder cables at their bad end. It is the cheapest known part so far. Parts without a price: the second type's fuel store and its building, the operator's charge, the second circuit of the line. "At least EUR ..."; not called the cheapest while the store has no price.
- **Prices (ENGINE-PRICE-1, 23 December, under the night rule; confirmed by finance, marked assumed):** 633 EUR/kW for every 10 MW engine in the cost column, gas or diesel, marked assumed. The library's 581 for the gas engine is a gas turbine's price (E5-31). Two fuels: 655, which adds 0.4 million to 4 + 2. The 458 stays for the microgrid's 3 MW class.
- **Break-even against one type: about 950 EUR/kW, its fuel store included** (3 x 633 / 2). Below it 4 + 2 costs less than 7 gas engines, both with two transformers; above it, more. In other words: at 633 the store with its building, spare parts and first filling may cost up to 6.3 million, with two fuels at 655 up to 5.9. The published range of the engine alone goes up to 1,765, so the answer depends on a quote. The store itself is 1,210 EUR/m3, assumed: about EUR 0.9 million for 7 days of two engines at full load, and 0.6 million for the first filling. The second circuit and the operator's charge are the same for both.
- **Without drawing** (`../repro/engine_chain.py`, GK A2's method, both agree within 0.02), two transformers: 4 + 2 1.28, 6 of one type 4.00, 4 + 3 0.76, 7 and 8 of one type 1.87, 4 + 4 0.63; 4 + 1 is 3.47, over the goal. These hold where the drawn ranges above are wider.
- **With engines of one type: 7 with two transformers,** if the site's country keeps the gas supply's bad end low enough: next point.
- **One transformer and no spare stated: only 4 + 4 is under 3,** and by the plan's step 4 (half way to 8 of one type: 3.1 to 3.2) not decided. So the data centre as it stands needs a second transformer or a spare first.
- **A spare counts only when the user has entered or confirmed its time** (GK A2): it is the site's own promise, not a failure figure. Until then the row counts as without one. 192 h (IEEE 1979) is shown as an example, marked as an estimate.
- **The length of the line has no value in the template.** The user types it; until then the result names it as missing and two transformers read "not decided". In the example the line matters little: 5 km add 0.02 h/yr with 4 + 2.
- **Built by P0:** `SharedLimit` in `services/adequacy/board_split.py`, `claude/board-two-sections` @7a5bec99. Both main sections without the coupler, 6 engines taken as independent: 0.050 h/yr at 12.31 %, 0.033 at 5 %. The tables here have 0.02: they leave out that one circuit is down while the other's section is lost, 2 x 1.24 h x 1.1 % = 0.03. So every figure with two transformers rises by 0.03; no verdict changes.
- **Both circuits share one limit of 40 MW** in the table. Two rows of 40 MW must not add up to 80. **What they share as an outage:** the line (both circuits at once) and one cause in both transformers; a single transformer or breaker takes one circuit only.
- Each transformer has its own breaker, and the price holds it: the added one brings a 132 kV and a 33 kV bay, the standing one keeps its own.
- **Price, library, 2025 euros:** 132/33 kV 50 MVA 1,548,000 plus bays 343,600 and 69,000: **EUR 1.96 million,** plus or minus 30 %. 50 MVA because 40 MW need more than 40 MVA at a power factor below 1. Another published price for a 110 kV transformer bay is 2.0 million (`../cost-path.md`): then about 3.6 million, still below one engine. A spare costs at most the 1.55 million of the unit.
- **The gas supply is not in the table; it decides for one type.** Bad end (GK A2, `gas-supply.md`, `claude/assumed-range-templates` @e08d42dbb7): by the site's country, Germany 0.78 h/yr, country not stated 9.3. It stops every gas engine at once, and the grid's 40 MW do not carry the site, so for one type it counts in full. With a second type on its own store it counts only while those engines are down too (`../repro/engine_chain.py`, with the 0.03 above):

  | Two transformers | Germany | Country not stated |
  |---|---|---|
  | 7 gas engines | 1.90 + 0.78 = **2.7** | 11.2, not decided |
  | 4 + 2, half way | 2.67 + 0.02 = **2.7** | 2.67 + 0.18 = **2.9** |

  Checked by GK A2. Neither has room for much more. One engine of the second type and the grid carry 49.8 MW, exactly the site's highest need; with more load both would be needed in the peak hours. Until the engine draws the gas supply (E4-42), one type on the gas line reads "not decided: the gas supply line isn't in this figure".
- **With a contract that lets the supplier cut the gas, the gas engines are no backup** (GK A2): a yes-or-no question to the user. Extreme cold and a gas shortage are not counted; the result names them.
- Not in the table either: the engines' own feeder cables, the UPS battery.
- 3 + 3 (GK A2: 1.1 to 1.2) would replace a standing engine here; on the microgrid it is the design offered first.
- **For the owner, in one line (GK A2):** the published 18.4 h/yr is an average of sites; in a bad year of the largest fleet counted, transformers were out five times as long.

## Conditions of SECOND-ENGINE-1 (coordinator, 23 December). They hold over the text below.

1. The result never reads a plain "Reached", also not in the report, the export or the assistant, but "Reached, if the two types share no cause of failure".
2. 3 + 2 on the microgrid stays "not decided".
3. The best design of one type stands beside it, with cost and hours.
4. Every missing price is named, not only the store's. A price taken from the first type is marked assumed. The sum reads "at least EUR ..." and the design is not called the cheapest.
5. The data centre's 4 + 2 counts only once GK A2 has checked it; the staged data centre is calculated in the plan and needs the same check.
6. Offered from the network, never by template name; no sentence about it where there are no engines.
7. One switch turns the offer off.
8. The second type has its **own fuel store.** On a site with a gas line, a second type on that line does not meet this: the table for the data centre holds for a type with its own store.
9. The sea cable as a standby: only when the user switches it on (SEA-CABLE-1, owner, 24 December), issue 44.

## Conditions

1. **On offer, for any site with engines, read from the network:** a second kind of engine with its own failure group, with or without its own fuel store. Never "the same unit once more" only. No template names.
2. Up to the number of engines the board and the island rule allow; the search decides between more of one kind and a second kind by cost.
3. Failure group and fuel store are facts of each unit, shown and editable. Two kinds share nothing only if the user or the offer says so; the result names it.
4. **Records typed in:** per group of engines the number of engines, years, failures, hours out and failed starts. The app uses the upper end of the two-sided 95 % range for the rate **and** for the hours per repair, never an average. Without a single failure: rate up to 3.7 / engine-years, hours from the published 478. Example: 4 engines, 5 years, 3 failures of 48 h: up to 0.44 a year and 233 h, so 1.2 %. Joint failures stay the published ones; a site's records can't show them. A record too short to beat the published bad end says so.
5. **The result names the reason and the figure to enter,** when the engines' range alone decides. Draft for UX: "Not decided: published records put engines like these out of service between 0.2 and 12 % of the time. The goal is reached with your records at 3 % or less. Enter: failures and hours out per engine and year." The 3 % is worked out for the design shown, not a fixed text.
6. The result shows both ways side by side: the cheapest design that holds at the bad end, and what the records would have to show for the cheaper one.
7. Designs that split a board that already stands carry the price note of issue 37, "at least EUR ..., the rebuild and its outage are not in it", and follow its order in the answer. On both example sites every design that reaches the goal is one of these.
8. The second fuel store costs 1,210 EUR/m3 without fuel, marked assumed (finance gatekeeper, 23 December). Its building has no price yet.
9. **How the engines and the sun are dealt to board sections is part of the design,** tried by the search and shown: few beside the grid connection, the rest on the other section. Issue 37 deals them in turn today.
10. **Grid and engine outages are counted together, with the connection's real size.** The search never assumes that one of them carries the site (GK A2).
11. **A second transformer at the grid connection, and a spare, are tried beside the engines** (issue 06, condition 11). Its section of the board is part of the design.

## Tests, each with a mutant that fails it

- Two kinds with nothing shared against the exact product; the mutant puts them in one group.
- All of a kind out together at the stated rate.
- Engines hit per year equal m x one engine's rate, for groups of 2, 3, 4 and 6; the mutant uses m/k.
- The figure to enter: with it the design is just under the goal, one step above it is not.
- Records of 1 engine and 1 year without a failure do not prove 0 %.
- What hangs on a lost section is gone, sun and wind included; the mutant leaves the solar plant in.
- **Two transformers:** by hand, each circuit out 97.7 h/yr, independent, each able to carry the load, no engines: 97.7 x 97.7 / 8,760 = **1.09 h/yr**, and 1.5 more from one cause: **2.59.** The mutant that adds the two gives 195.4. Double line of 5 km: each circuit 98.55, both at once 0.15 more: 2.76. No length typed, or two cables in one trench: never "reached".
- **Two circuits, one limit:** two rows of 40 MW on a connection of 40 MW, load 45 MW, no engine: short all year. The mutant that adds them gives 80 MW and hardly any shortage.
- **The grid connection never carries more than its rating.** By hand: grid 40 MW, out 18.4 h/yr (0.21 %); load 45 MW; two engines of 10 MW, each out 10 % of the time, independent, no battery. Short whenever the grid is out, or both engines are: 0.0021 + 0.9979 x 0.01 = 1.208 %, **105.8 h/yr**. The mutant without the limit gives 18.4. A second case with the engines' board section lost and one engine beside the grid: short 10 % of that time; the mutant gives 0.
- A site without engines: neither offer nor sentence.

## Templates (ALL-TEMPLATES-1)

| Template | Applies |
|---|---|
| Microgrid | yes, table above |
| Microgrid, staged | yes, per stage; engines of a later stage may be the other kind |
| Data centre | yes, only while the grid is out |
| Data centre, staged | yes, per stage; before the grid connection is there the engines carry the site alone, as on the microgrid: **not calculated** |
| Own site (`eh_site`) with gas or diesel engines | yes |
| Hydrogen, single and staged | fuel cell only if the user counts it as backup; the same rule then |
| Hybrid plant; concentrator, staged; ammonia, staged | does not apply: no engine |
