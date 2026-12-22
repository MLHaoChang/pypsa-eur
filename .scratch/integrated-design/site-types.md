<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# P11: the integrated design for every site type beside the data centre

Plan, 22 December 2026, master 05ac647b. No product code yet. **Run** = I ran it for this plan (`repro/walk_site_types.py` on the app's own routes, `repro/product_outage.py` as a prototype). **Read** = code or source text only. Builds on `packages.md`, `generic.md` and `state.md`.

## In short

1. **One simulation can serve every site type.** A prototype with no template name in it dispatches electricity, hydrogen and ammonia, with stores, through drawn outages (Run). It takes about 1 s per simulated year on one core. Today's simulation covers electricity only.
2. **Lost product is a real figure, not a detail.** On the least-cost plans the site's electricity is served to 99.99 % or better, but only about 98.7 % of the hydrogen and 97 % of the ammonia is delivered (Run, prototype, 20 to 40 draws).
3. **The microgrid cannot reach its goal by adding diesels or batteries.** Its hospital hangs on one feeder: 87.6 h/yr against a goal of 3 (Run, today's certificate). A second feeder must be among the offered upgrades.
4. **The reserve-margin search and the cost-reliability front refuse all five site types,** because the grid behind the connection has no outage data (Run).
5. **Decided by the owner:** a site that sells a product aims for 99 % of its contracted yearly amount by default. See the end.

## What the goal means per site type

| Site type | Goal and unit | Proposed default | Source |
|---|---|---|---|
| Microgrid, single and staged | Hours per year in which load is not served, for all load and for the hospital by itself. Energy not served beside it | **3 h/yr**, as the app proposes today | Reliability standard of Great Britain and France, 3 h/yr ([EPRI table](https://msites.epri.com/resource-adequacy/metrics/practices-and-standards), 2021-2022). The same page lists Spain's island grids at one day in ten years, which is stricter and counts days, not hours |
| Hydrogen, single and staged | Share of the contracted hydrogen delivered per year, in % and t. Beside it: hours below the contract, and hours of process load not served | **99 %**, assumed (PRODUCT-GOAL-1) | No public figure for industrial hydrogen delivery found. Nearest: 99 % availability target for hydrogen refuelling stations ([Clean Hydrogen JU](https://www.clean-hydrogen.europa.eu/knowledge-management/strategy-map-and-key-performance-indicators/clean-hydrogen-ju-sria-key-performance-indicators-kpis_en); the values 96, 98, 99 are read as 2020, 2024, 2030). That counts hours open, not yearly amounts |
| Ammonia, staged | Share of the contracted ammonia delivered from own production per year, in % and t. Bought-in ammonia is shown beside it with its cost, and does not count: with it every plan reaches 100 % | **99 %**, assumed (PRODUCT-GOAL-1) | None found for ammonia. A yearly contracted amount is the usual form: H2Global sets penalties for missing it, no percentage published ([Slaughter and May, 2023](https://slaughterandmay.com/media/zt0j3y22/h2global__the_emergence_of_a_new_standard_offtake_agreement_for_synthetic_fuels__4265pdf.pdf)) |
| Hybrid plant | Export delivered, in % of what the same plant would deliver with no failure. Beside it: hours per year with the export connection out, and MWh lost | **97 %** | Wind: 97.6 % operational availability and 96.9 % average contract guarantee (Sandia, [SAND2013-7288](https://www.osti.gov/servlets/purl/1096478)). Solar: median 99 % ([OSTI 2318550](https://www.osti.gov/biblio/2318550)). These count time, not energy |
| Concentrator, staged | Share of the planned concentrate shipped per year, in % and t. Beside it: hours of site load not served | Site load **3 h/yr**; concentrate **99 %**, assumed (PRODUCT-GOAL-1) | No primary source found. A 92 % concentrator availability appears in a press summary of one project; it is a design figure for the plant, not for deliveries |
| Heat | Share of heat served and hours below the demand | none yet | - |

The European hydrogen auction ends a grant below 30 % of the yearly volume over three years ([draft terms, IF26](https://climate.ec.europa.eu/document/download/83a8b8a1-e85e-4702-bddb-7743bb58410b_en?filename=if_hydrogen_auction_tnc_en.pdf)). That is a subsidy rule, far too low for a design goal.

**Rules for all.** The goal holds in every investment period, never on average. A user's value always wins; a default is marked "assumed". A site can hold several goals at once (load and product). An index with no meaning for a site is refused, not shown as 0.

## What the steps do today

Run once each on the templates as shipped (the concentrator on its first period only), up to four at a time, so times are rough.

| Step | Microgrid | Hydrogen | Hybrid plant | Ammonia, staged | Concentrator, staged |
|---|---|---|---|---|---|
| Goal shown | 3 h/yr, assumed | none | none | none | 3 h/yr, assumed |
| Baseline, electricity, as shipped, all candidates at zero | 6.2 ± 2.4 h/yr; staged 486 | 1.6 ± 0.9 h/yr | **refused**: nothing to sample | 5.6 ± 2.6 h over three periods | **293 ± 43 h, about 8.5 times too high** (note 1) |
| Least-cost solve | 4 s; staged 35 s | 4 s; staged 8 s | 13 s | 60 s | 43 s for one period, 142 s for all three |
| Simulation on that plan | 0 h; staged 0 h (note 2) | 2.0 h/yr; staged 9 to 23 h/yr by period | **refused** | 6.6 h over three periods | 151 h/yr, wrong (note 1) |
| Search by energy cap | "met" at 3 h (note 2) | "met"; staged **unreachable**: the cap never binds | **refused**: no value of lost load | **unreachable**: the cap never binds | **unreachable**: the cap never binds |
| Search by reserve margin; front | **refused** (note 3) | **refused** | **refused** | **refused** | **refused** |
| Reliability study | runs; certificate **fails at 87.6 h/yr** | runs, but no certificate: no goal | **refused**: no value of lost load | runs (306 s), no certificate: no goal | runs (339 s); certificate **fails at 8.4 h/yr** (note 1) |
| Campus draft and grid study | run (50 s; staged 123 s) | run (60 s; staged 167 s); reactive power needs the added measures | runs (19 s); **no cable in the library** for the connection | run (60 s) | run (20 s); **no transformer in the library** for the connection |
| Grid checks | N-1 fails in 4 of 18 cases (staged 12 of 84) | N-1 fails in 2 of 14 (staged 6 of 54) | nearly all "unknown" | N-1 fails in 6 of 24 | N-1 fails in 2 of 4; each mill start dips the voltage by 30 % against a limit of 3 %; weak grid flagged |
| Control strategy | **"Run the campus study first"** after a finished study (note 4) | **incomplete**: no fault level at the hub bus | as microgrid | **incomplete**, as hydrogen | **incomplete**, no fault level at the site bus |
| Study chain | every stage "not run"; closed to this template | same | same | same | same |
| Investment case | runs | runs | **refused after the grid study** (note 5) | runs | **refused** (note 6) |

1. One period, as the two concentrator figures here are: with the connection out 0.2 % of the time, about 17.5 h are expected; the plan gives 151 h. Each hour of this template stands for 8.5 hours of the year, and the figure is too high by about that factor. Likely the step-length fault E4-03; the code was not checked. The certificate of the reliability study gives 8.4 h/yr on its own plan, so the two views of this site do not agree.
2. These two views leave out the hospital feeder and say so in a note, yet the headline reads "met". The same site then fails its certificate. The integrated result must use the certificate's scope only.
3. The refusal names the source behind the grid connection (`mainland_supply`, `grid_supply`): it has no outage data. The connection itself does have them.
4. The study had finished without error, so the message is wrong or its strength table is missing on these sites. Cause not looked at.
5. The campus library is priced in 2025 money and the plant in 2030, with no conversion. So choosing electrical assets blocks the finance step on this site.
6. `value_flows_not_configured`. The walk built this template on one period only, so this may come from the walk and not from the app. Not looked at.

**Concentrator.** It does solve: 43 s for one period and 142 s for all three, with other runs beside it. The earlier 85 s in `state.md` was a limit set too short.

**Not run at all:** the frequency loop, the joint electrical optimisation, the sizing loop (it needs power-quality tags that no template here carries), chat and reports.

## What the simulation must add

**Proposal: one dispatch under drawn outages for the whole site** in `adequacy/product_reliability.py`. It reads the network, not the template. Each unit gets its own outage history. The dispatch then serves loads and products as well as it can, and stores and tanks carry over from hour to hour. That gives lost hydrogen, ammonia and concentrate, and shows when a store bridges an outage of electricity or of the electrolyser.

Prototype, least-cost plan, last investment period, full year of hours built from the template's own hours (Run):

| Site | Served, electricity | Served, product | Hours below the contract | If outages were known in advance (5 draws) | Time per year |
|---|---|---|---|---|---|
| Hydrogen, single | 99.99 % | 98.7 % (worst year 96.1) | 112 h/yr | 99.2 % | 1.0 s |
| Hydrogen, staged | 99.99 % | 99.4 % (worst 97.3) | 53 h/yr | 99.3 % | 1.0 s |
| Ammonia, staged | 100.00 % | 97.0 % (worst 95.2) | 451 h/yr | 98.4 % | 1.2 s |
| Concentrator, one period | 99.87 % | 100 % | 0 h/yr | 100 % | 0.6 s |
| Microgrid, staged | island 100.00 %, hospital 98.8 % | - | island 0, hospital 108 h/yr | hospital 98.7 % | 1.4 s |
| Microgrid, single, as shipped | island 100.00 %, hospital 98.8 % | - | island 0.5, hospital 104 h/yr | island 100 %, hospital 98.8 % | 1.1 s |

These are method figures. 20 to 40 draws leave wide ranges. The concentrator's 100 % says little: none of its crushers, mills or flotation cells has outage data. On the same five draws the ammonia plant delivers 97.6 % without foresight and 98.4 % with it.

**No foresight.** A plain optimisation over the year knows every outage in advance and saves for it. The proposal plans again at every outage and treats the present state as lasting.

**Run time.** 2,000 draws at 1 s are about 35 minutes on one core per design and period. A search with 20 designs over three periods takes about 9 hours on four cores, before load flow. That fits the 24 h limit, but it must be measured on the real engine with the plant limits below.

| Simplification in the prototype | Full model | Plan |
|---|---|---|
| Synthesis and mills run at any load | minimum load, start-up time, minimum downtime (the templates have the data) | **build**; measure |
| Wind, solar, the synthesis plant, crushers and mills never fail | outage rate per turbine, inverter block, plant | **missing data**: templates carry none. Sandia gives fleet figures for turbines; the rest needs sources |
| One week repeated over the year | a year of weather | **missing data** in the week-based templates; the hybrid plant has a full year |
| Stores start full | start from the end of a run-in year | **build** |
| Outages independent | common causes and maintenance windows | reuse what P2 builds |
| No network inside the site | load flow of each outage state | P3 and P4, unchanged |

**Hybrid plant.** It has no load, so the reference is its own delivery without failures on the same weather hours. Both runs use the same dispatch. Its two connection links (import and export) are one physical connection and must fail together; today they would be drawn separately.

**Checks before any figure is shown:** on a site with electricity only the new dispatch must agree with `mc.py` on the same draws; a one-electrolyser-one-store case must match a hand calculation; no store, and a store larger than any outage, are the two limits.

## Units offered as upgrades

| Site type | Offered by the template today | To add |
|---|---|---|
| Microgrid | diesel, battery; staged also solar and wind | **second hospital feeder**; repair or backup of the sea cable (it has no outage data) |
| Hydrogen | wind, solar, battery, fuel cell; staged also electrolyser | electrolyser in the single template, hydrogen store in both, second grid connection |
| Hybrid plant | battery only | second connection circuit or transformer; spare parts, as shorter repair |
| Ammonia | wind, solar, battery, electrolyser, hydrogen store, tank | second connection; the synthesis plant is fixed |
| Concentrator | solar, battery, ore stockpile | backup generator, second connection, spare crusher or mill, concentrate shed |

An added electrolyser of any size counts as one machine today. Several small ones and one large one must differ. That is P5's unit size.

## Grid checks per site type

| Check | Microgrid | Hydrogen, ammonia | Hybrid plant | Concentrator |
|---|---|---|---|---|
| Voltage, loading, N-1, fault level | yes, as an island | yes | yes | yes |
| Reactive power at the connection | only with the sea cable in service | yes, as a demand site | yes, as a **generating plant** | yes, as a demand site |
| Frequency and grid-forming control | **decisive** | only if it is to run as an island | not as an island; response to grid frequency yes | only if it is to run as an island |
| Weak-grid strength | island strength | yes | yes | yes, weak connection |
| Harmonics, flicker, motor start | motors, converters | electrolyser rectifiers | converters | **mill motors** |
| Ride through a voltage dip | converters | electrolysers and process | **required of the plant** | mills |

Which grid-code class each site falls into is my reading and goes to GK GridSpine before it is built.

## Heat

No template has a heat network. One would need: a heat demand profile, supply and return temperature, at least two heat sources (heat pump, boiler or cogeneration unit) with outage data, a heat store, and pipes with losses. With a heat bus, heat pump and store the dispatch above would cover it with no new engine. A model of flow and temperature in the pipes would be new. Proposal: a template after the ammonia slice.

## One engine, one description

No code per template (GENERIC-1). The description is `site_facts.py` from `generic.md`. This plan needs these facts there: goals with subject, unit, default and source; which stores may bridge; whether bought-in product counts; offered units; links that are one physical connection; whether the site must run as an island.

Found while running, for the inventory in `generic.md`:

- `flow_scope.NO_VERDICT_TEMPLATES` lists three templates that get **no reliability verdict**. It goes together with `noVerdict.tsx` once these sites have a goal.
- `ic_counterfactual.existing_assets` and `headline_kpis.MICROGRID_TEMPLATES` name the microgrid templates.
- `process_loss.py` already gives expected lost tonnes for a link outage, without a template name. It takes one average outage at a time. Keep it as a cross-check.

## Slices

| Slice | What it proves | Needs |
|---|---|---|
| **1. Microgrid, single** | the whole chain on a site without a grid, with the feeder as an upgrade | P0 merged; P3 for the island load flow |
| 2. Microgrid, staged | the goal in every period with growing load | slice 1, P10 |
| 3. Hybrid plant | the export goal; simplest product, no store chain | P11 engine, outage data for wind and solar |
| 4. Hydrogen, single then staged | product and store; electrolyser as an upgrade | P11 engine |
| 5. Ammonia | two stores in a row, minimum load | slice 4 |
| 6. Concentrator | tonnes, stockpile, mills | slice 5, and a solve that finishes |

The hybrid plant comes before hydrogen, because its goal needs the least new simulation. Confirmed by the planning lead: T2 and T3 in `packages.md` swap.

**"As first dimensioned" needs a solve on three templates.** Ammonia ships with no store and no tank, the hydrogen hub's staged plan and the staged microgrid grow beyond what they ship with. Their baseline is the least-cost plan with no outages, not the shipped sizes: the staged microgrid's 486 h above is mostly missing capacity, not failures.

## Decided on 22 December

- **PRODUCT-GOAL-1 (owner, relayed by the coordinator).** Default goal of a site that sells a product: 99 % of the contracted yearly amount, marked assumed, changeable. Offered and not chosen: 95 %; the cheapest plan including the contract penalty; no default.
- **Hospital feeder.** The 87.6 h/yr rests on one template value without a source beside it (1 % unavailable, 8 h repair). It gets a published source from its own builder (coordinator).
- **Planning lead.** The facts above go into `site_facts.py`; package G builds it and needs the list. A feeder or connection can be an offered unit (C19 of the contracts review). Every figure and verdict uses the certificate's scope, feeders included; the "met" of the energy-cap search is never shown as the verdict.
