# Where each point of the template review went

Planning lead, 31 December 2026. Source: section C of `../one-template-2026-12-30/review-2026-12-31/templates/combined.md`, 51 points. Read on master 01dbd662 by search and reading, nothing was run. "Dropped" means: is there already or decided otherwise.

## Shown or asked, but not counted

| Point | On master today | Task |
|---|---|---|
| Fuel on site | tank size and a tank that runs empty are open PRs | 82 with #3352, #3324, #3594 |
| Time to the next delivery | shown "never counted", `gridspine/schema/island.py:227` | 82 |
| Non-firm connection 2027, mining | window of 1,030 h without the cut hours, `eh_concentrator.py:96` | 85 |
| Smallest load and run times | two-step planning in #3416 | #3416; on the full year: 85 |
| Planned stops | count for electricity (`mc_loop_runner.py:599`), not for products; the app has no words "not counted yet", studies note "not modelled here" | 83 |
| Restart time after a trip | dip screen only | 83 |
| Bond Wi, F80, P80 | ledger rows only | 16 |
| Mainland price, CO2, cable ramp | in the network with the cable open | 25 |
| Import "for auxiliaries" | no such load, `eh_ipp.py:456` | 91 |
| Battery wear cost | as read | 57 |
| Power contract settled after the run | as read | 57 |
| Eight ready cases | declared only | 37 |
| Loop and store pressure, temperature | shown only | 16 |
| Grey hydrogen can't be bought in the plan | money case only, `eh_staged_hubs.py:222` | 36 |
| Cooling runs through a transfer | critical, no UPS, `eh_templates.py:918` | 86 |
| Process units, wind and solar never fail | ranges exist (`assumed_ranges.py:118`), values come with #3295 | #3295; test in 83 |
| Ride-through curve of another drive | as read | 76 |
| The moment the tie opens | tie open in all hours | 25 |
| Missed hydrogen priced as electricity | `voll` 5,000 for all, both hydrogen templates; ammonia has its own penalty | 84 |

## Missing or without a place

| Point | Task |
|---|---|
| Industry units and conversions | 36, page 46 |
| Grid supply yes or no, tariff, outages, export | 25, page 45 |
| Kind of changeover | 88, page 51 |
| Monthly peak charge | 48, values 77 |
| Arrivals, stay, way of charging | 87 |
| Ship calls, berths, connecting time | 87 |
| Cranes, reefers, yard vehicles | 87 |
| Steam levels, let-down | 36 |
| Waste heat, reach of a heat pump | 36 |
| Cost per stop or event | per unit: 50. Per event: dropped, FAILURE-COST-1 |
| Delivery lots | 36 |
| Buy-in, sales price, penalty | 36 |
| Make-up period | 50 (the engine takes one per product, `product_system.py:61`) |
| Load-out rate, late ships, shed size | 80; late ships 36 |
| Order of switching off, several groups | 88 |
| Retire, replace, overhaul | 34, 35 (unchanged) |
| Air separation | 90 |
| Electrolyser: smallest load, standby, part load, stack, compressor | 90 |
| Two efficiencies | 76 |
| Green rule | 51: "not checked" until a rule exists |
| Hours calculated, place not read | 85, page 47 |
| Heat and cold kept in goods | 36 |
| Space and permit caps | 22, 40, 41 (unchanged) |
| Island surcharge, household tariff, owner's tax | 77, 39 |
| Litres, price per litre, fuel curve | 48 |
| Store, loop and battery hours fixed | 25 |
| Connection agreement: cut hours, compensation, series | 16 |
| No grid charging, cycles, reserve markets | 91; reserve markets stay in 48 |
| Poor-year yield, availability | 91 |
| Peaks inside the hour | shown: 87. Finer steps in the plan: dropped for now |
| Engine fails to start; transfer back; chiller restart; service penalty | #3385; 86; 86; dropped (cost per event) |
| UPS forced to 1.1 x | only the default is 1.1 x; a UPS below the critical load is refused (`eh_site.py:341`): 88 |
| Budget, loan, grant | 51 |
| Value for lost load "0 today" | dropped: every template with a load has 5,000 EUR/MWh; only the hybrid plant, which has no load, has 0 |

(The second table has 34 rows because three of the source's rows are split.)
