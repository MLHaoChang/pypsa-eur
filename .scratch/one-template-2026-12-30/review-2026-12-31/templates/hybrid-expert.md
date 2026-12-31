# Hybrid power plant (wind and solar with battery), Expert reader (part 1)

Code read on current master (S/wt-master, 01dbd662b0, 31 December); design papers in S/wt-news/.scratch. Files: `project_templates/eh_ipp.py`, `eh_ipp_hybrid/{eh_template,cases,solver_config}.json`, `business_case_presets/eh_ipp_hybrid.json`, `models/commercial.py` (ConnectionAgreement, PpaContract, CfdContract, ReserveProduct), `services/commercial/connection.py`, `services/solver/{battery_wear,reserve_products}.py`, `services/asset_schema/fields.py`.

## 1. Who I am

I have built the cases for co-located wind, PV and battery for years: yield and clipping in HOMER and my own sheets, dispatch against price curves and reserve markets in PLEXOS, grid-code studies in PowerFactory. I think in the point of interconnection, export limit and overbuild, curtailment by cause, capture price, PPA shape, battery cycles and warranty, availability guarantees, and debt cover on a P90 yield.

## 2. What the site consists of today (template values)

- Buses: poi 110 kV and grid 110 kV. No collector network, no plant transformer, no line to the substation.
- Wind 60 MW and PV 50 MWp (41.7 MW AC at DC/AC 1.2), both fixed new builds. 101.7 MW behind a 70 MW export limit (overbuild 1.45). Import limit 20 MW. Import and export are marked as one physical connection, so one outage takes both.
- Battery: may be built, 0 to 50 MW at 2 h, round trip 0.88, AC coupled at the poi. No cost per MWh discharged; the sizing charges the wear of the cells by their use.
- One hourly year, 2030 (8,760 h). Profiles synthetic at a reference point (51.2 N, 10.4 E) until the place is set.
- Day-ahead price: an assumed shape (mean 75.8 EUR/MWh, 148 negative hours); two observed series ship beside it (DE-LU 2024 and DK1 2024) and fill nothing until picked.
- PPAs: financial, pay as produced, 70 % of each plant, wind 65 and PV 50 EUR/MWh, 10 years, suspended at negative prices. They settle after the calculation, so they never change the battery size.
- Goal: 97 % of what the plant as first sized delivers without failures (share delivered, on the export).
- Finance: WACC 7 %, cost of equity 9 %, escalation 2 %, 25 years, German tax; degradation PV 0.5 %, wind 0.3 % per year; equipment costs in 2025 EUR, converted to 2030 EUR in the case.
- The template switches the groups "grid" and "control" off: no load flow, short circuit, grid code or island study is offered.

## 3. Parameters I expect, by my name for them

"Engine" = read by a calculation today. Default = the template's value.

### Connection, contract limits, curtailment

| Usual name | Where I look | Default today | Engine | Held today |
|---|---|---|---|---|
| Export limit at the point of interconnection | Network > Grid connection | 70 MW | yes | Link grid_export p_nom |
| Import limit (auxiliaries, grid charging) | same | 20 MW | yes | Link grid_import p_nom |
| Import and export share one cable | same | yes | yes | physical_connection "grid connection" |
| Connection agreement: firm, non-firm static, non-firm dynamic, flexible | Inputs > Contracts | none set | yes | ConnectionAgreement.kind; the export link's size is the only limit today |
| Curtailment by the network operator: hours per year, compensation | Inputs > Contracts | none | yes | curtailment_hours_per_year, curtailment_compensation_eur_per_mwh; both listed as having no place on screen (settings_known_gaps.txt) |
| Export limit as a time series (dynamic limit) | Inputs > Time series | none | yes | envelope; also without a place on screen |
| Date the connection is available | Network > Grid connection > Years | none | yes | available_from |
| Outage of the connection | Network > Grid connection > Failures | 0.2 %, 12 h (assumed, no source) | yes | ledger |
| Curtailment at negative prices | Inputs > Contracts | PPAs suspended at negative prices | yes | suspend_on_negative_price |
| Cost of curtailing a unit | Network > unit > Cost | none | yes when given | curtailment_cost |
| May the battery charge from the grid | Network > Battery > General | yes, up to the import limit | no switch | named only in the note of the import limit |
| Network charge on import, on injection | Inputs > Prices | 20 and 0 EUR/MWh | yes | ledger |
| Ramp limit at the connection | Limits > Grid code | 2 MW per minute (assumed) | unknown here | ledger connection_ramp: taken from the 20 MW import, not the 70 MW export, and written for a load connection; the grid group is off |
| Reactive capability, Q(U), power factor range at the connection | Studies > Grid code | empty | not for this template | q_max_mvar and q_min_mvar exist per generator; grid group off |
| Fault ride-through, fault level, short-circuit ratio | Studies > Grid code | none | not for this template | grid group off |
| Grid-forming battery, start from a dead bus as a service | Network > Battery > Technical | none | not for this template | control group off |

### Yield and plant

| Usual name | Where I look | Default today | Engine | Held today |
|---|---|---|---|---|
| Wind and PV hourly yield; source of the weather year | Inputs > Time series | synthetic, deterministic | yes | profile generator; ERA5 or own file to replace |
| P50 and P90 yield | Inputs > Time series | shown in the profile comparison | partly | one series is calculated; a P90 case is not among the eight cases |
| DC/AC ratio, inverter clipping | Network > PV > Technical | 1.2 | yes | dc_ac_ratio |
| Wake, electrical and other losses | Network > Wind > Technical | none stated | unknown | inside the profile; no field found |
| Technical availability of turbines and inverters | Network > unit > Failures | none | yes when given | forced_outage_rate, availability; good and bad case of failures per year |
| Share of the fault-free export that must be delivered | Limits > Reliability | 97 % (the app's default) | yes | site.goals share_delivered |
| Degradation per year | Network > unit > Years | PV 0.5 %, wind 0.3 % | yes | finance.degradation_by_asset |
| Battery: power, duration, round trip, standing loss | Network > Battery > Technical | 0 to 50 MW, 2 h, 0.88, 0 | yes | StorageUnit bess |
| Battery duration chosen by the optimiser | Limits > Sizing | fixed at 2 h | yes | lever "Battery duration", off |
| Battery wear: calendar and cycle fade, end of life, replacement | Network > Battery > Years | generic LFP curve; cells replaced when worn out | yes | battery_wear.py, finance degradation; counts every MWh as a full-depth cycle (high side) |
| Hard cap on cycles per year, throughput warranty | same | none | no for this battery | exists only in the data-centre battery specification |
| Augmentation plan | same | none | no for this battery | as above |
| AC or DC coupling of the battery | Network > Battery > General | AC | no for this battery | as above |
| Auxiliary consumption | Network > Load | none (the template says no loads) | no | the import limit names auxiliaries, but no load exists |
| Collector network, plant transformer, line to the substation, their losses | Network | none | yes when added | lines and transformers exist as elements |

### Markets, contracts, guarantees

| Usual name | Where I look | Default today | Engine | Held today |
|---|---|---|---|---|
| Day-ahead price curve; bidding zone | Inputs > Prices | assumed shape; DE-LU | yes | export_price_ref, import_price_ref |
| PPA: pay as produced or baseload, physical or financial, price, share, term, first year, indexation, floor, cap, volume cap | Inputs > Contracts | as in section 2 | yes | PpaContract (start_year is new); a baseload PPA has no financial settlement |
| Contract for difference: strike, reference, negative-price rule | Inputs > Contracts | none | yes | CfdContract |
| PPA that steers the dispatch | Inputs > Contracts | off | yes | changes_dispatch |
| Capacity payment for the battery, with de-rating | Inputs > Business case | empty row; hint 20 to 60 GBP per kW a year (Ofgem 2024/25, not converted) | yes, after the calculation | business-case preset "IPP hybrid" |
| Guarantees of origin | same | empty row; hint 0.3 to 2.0 EUR/MWh (EEX 2026) | yes, after the calculation | same preset; typed MWh |
| Land lease, insurance | same | rows without a sourced default | yes, after the calculation | same preset |
| Reserve markets (FCR, aFRR, mFRR) for the battery | Inputs > Markets | none | not for this template | reserve_products is written for the backup storage of a data-centre project |
| Intraday and imbalance cost | Inputs > Markets | none | no | not found as an input |
| Availability guarantee, liquidated damages (EPC, O&M, battery supplier) | Inputs > Contracts | none | no | not found |
| Shortfall cost under a baseload or volume PPA | Inputs > Contracts | none | no | not found |
| Debt: gearing, tenor, DSCR target, sizing on P90 | Inputs > Finance | no debt | yes | finance.debt, DSCR in `services/finance`; sizing on P90 not found |
| Sensitivity cases | Studies > Cases | 8 declared (low price, cannibalised shape, PPA price −10 %, merchant-heavy, longer PPA, cheap battery, tight connection 55 MW, faster degradation) | not yet | cases.json: "nothing lists or applies them" until the sensitivities work is built; made by hand with Duplicate today |

## 4. Jobs I would try first (first-click test)

1. Lower the export limit from 70 to 55 MW and read curtailment and battery size.
2. Enter the connection offer: non-firm above 50 MW with 300 h of curtailment per year, compensated.
3. Replace the price curve with DE-LU 2024 for export, import and both PPAs in one step.
4. Change both PPAs to 30 % share and 15 years.
5. Let the optimiser choose the battery duration between 1 and 4 h.
6. Limit the battery to 1.5 cycles per day.
7. Forbid charging from the grid.
8. Add FCR for the battery with a price series.
9. Upload my measured wind series and keep the PV one.
10. Add a 10 km line and a 110/33 kV transformer and see the losses.
11. Run the eight cases and compare them in one table.
12. Ask for one result: curtailed MWh by cause, per month, for the wind farm.

Today: jobs 6, 7 and 8 end in "not there"; job 11 has data but no function; job 2 has a model but no place on screen.

## 5. Results I expect, in depth

- Per plant: yield, exported, curtailed (MWh and share), split by cause: export limit, negative price, network operator, connection outage.
- Capture price and capture rate per plant (exists as a result per unit); hours at the export limit; hours with negative prices.
- Share delivered against the 97 % goal: what was lost, by cause (connection outage, unit outage).
- Battery: charged from wind, PV and grid; cycles per year; wear cost (named on its own in the objective, never in the cash flow); year of cell replacement; revenue by source; value of one more MW and one more hour.
- Connection: the value of one more MW of export limit (shadow price), per hour and per year.
- Revenue stack per year: merchant, PPA settlement, capacity payment, guarantees of origin, network charges; with and without the battery.
- Finance: investment, NPV, IRR, LCOE, payback, DSCR per year when debt is set; all per case, side by side.
- Yield and price as duration curves; a table behind every chart; export per hour for my own model.

## 6. What would mislead me

1. "Generation only" with an import limit "for auxiliaries" but no auxiliary load.
2. The ramp limit is taken from the import limit of 20 MW and justified for a load; for a plant the export is what the operator limits.
3. The PPAs do not move the dispatch, the negative-price suspension does: both stand under "contracts" and act differently.
4. Eight cases are listed in the template and none can be run as a set.
5. Prices are from 2024 or assumed, the weather is synthetic: price and wind do not belong to the same year, so capture rates are off by an unknown amount (the ledger says so; the result page must too).
6. The battery's wear cost steers the size but is no payment: an expert who sees "wear cost" beside cash figures will add it twice or look for it in the cash flow.
7. No grid study for a plant that needs a grid-code certificate before it may connect: the app should say why it is off, not only leave it out.
