# Owner decisions on the library, 31 December 2026
Keys as in docs/agents/owner-decisions.md: LIBRARY-PRICE-PATH-1, LIBRARY-BATTERY-1, LIBRARY-ENERGY-PRICES-1, LIBRARY-THREE-VALUES-1, OUTAGE-DATA-5, LIBRARY-TRAFO-1, LIBRARY-OUTLOOK-1, LIBRARY-YEARS-1, LIBRARY-SOURCES-1, LIBRARY-INTERNAL-1. Details per option: `checked.md`.
| 2026-12-31 | LIBRARY-DATA-1 | How good is the library's data? | Owner: for the library, also a review and research to improve data accuracy, quality and completeness. Changes that move results go to the owner first (old value, new value, source, effect). | coordinator (ume5QucS) |
| 2026-12-31 | LIBRARY-DESIGN-1 | How does the library look? | Owner: a new design with suggested improvements, integrated with the chat assistant. | coordinator (ume5QucS) |
| 2026-12-31 | LIBRARY-YEARS-1 | How do library values change over the years? | Owner: show library values over the years visually, and offer a choice of projections, especially for the future. | coordinator (ume5QucS) |
| 2026-12-31 | LIBRARY-SOURCES-1 | Which data over the years does the library hold? | Owner: historical data as well as future projections from different studies, country releases, grid codes, estimates and so on. | coordinator (ume5QucS) |
| 2026-12-31 | LIBRARY-INTERNAL-1 | May sources with a restricted licence (IEA) be used? | Owner: yes, the data is for internal use only and is not passed on. Coordinator: kept in the private organisation library, not in the public repository. | coordinator (ume5QucS) |
| 2026-12-31 | LIBRARY-PRICE-PATH-1 | Which price path is the default for units built in different years? | Owner: current Danish catalogue, older steeper curve as low case, flat as high case; other sources selectable per project. | coordinator (ume5QucS) |
| 2026-12-31 | LIBRARY-BATTERY-1 | Battery upkeep and life? | Owner: 2.9 % of the cost a year, 20 years for a 2030 unit, 6,000 cycles. | coordinator (ume5QucS) |
| 2026-12-31 | LIBRARY-ENERGY-PRICES-1 | Gas, CO2 and power price over the years? | Owner: one published outlook for all three as default, with low and high; today's flat values as a named case; peak component in the grid charge. Source and figures shown to the owner before live. | coordinator (ume5QucS) |
| 2026-12-31 | LIBRARY-THREE-VALUES-1 | Electrolyser efficiency, own-site solar, onshore wind upkeep? | Owner: correct all three (0.612; 647 EUR/kW; 20.9 EUR/kW a year + 2.48 EUR/MWh); before/after for the templates first. | coordinator (ume5QucS) |
| 2026-12-31 | OUTAGE-DATA-5 | Hours without supply for one transformer without a spare? | Owner: two cases, 4 h a year typical (3 to 8) and 18.1 h pessimistic; replaces the single figure of OUTAGE-DATA-2 and -4. | coordinator (ume5QucS) |
| 2026-12-31 | LIBRARY-TRAFO-1 | Equipment above 40 MVA? | Owner: sizes to 200 MVA from the same list, substation works as its own kind, losses at the EU limit for new units. | coordinator (ume5QucS) |
| 2026-12-31 | LIBRARY-OUTLOOK-1 | Which outlook is the default for gas, CO2 and power? | Owner: "try to integrate danish and tyndp both values but keep tyndp mainly for future projections". | coordinator (ume5QucS) |

**OUTAGE-DATA-6 (31 December, after the above):** without a spare, "goal reached" must hold at 94 h a year (worst reported case); 4 h and 18.1 h are shown.

## Second round, 31 December 2026 (owner, as cards)

- **LIBRARY-BATTERY-2:** 4 hours 185 EUR/kWh, 2 hours about 210, range 110 to 245, marked uncertain.
- **LIBRARY-ELECTROLYSER-1:** 2,100 EUR/kW for builds to 2028, range 1,250 to 2,600, marked uncertain.
- **LIBRARY-GAS-ENGINE-1:** engines of 5 to 20 MW get their own price, 890 EUR/kW with connections (680 to 1,150), upkeep 18 EUR/kW a year and 8.4 EUR/MWh.
- **LIBRARY-FAILURES-1:** breaker and cable of 100 to 150 kV from the grid operators' 2024 statistics (figures held privately); hospital backup within 15 s (0.5 s where life is at risk) and 200 h of fuel, hospitals only. Transformer stays at one fault in 65 years.
- Every change shows old value, new value, source and effect on the ten templates to the owner before it goes live.
- Never beside the engine price a second time: the 890 holds the connections, so a template must not add them again.

## Truck depot and port: checked starting values (31 December 2026)

LIBRARY-CITE-1 (owner): single figures from public reports without printed reuse terms may be shown with source and year; never tables, pictures or text; an express ban (CSIRO, ENTSO-E site terms) keeps a report out.

| Template | Value | Default | Low | High | Source | Sure? |
|---|---|---|---|---|---|---|
| Truck depot | charger 50 kW, installed, EUR/kW | 985 | 700 | 1,300 | ICCT 2022, raised with consumer prices | unsure, public chargers |
| | charger 150 kW | 675 | 500 | 900 | same | unsure |
| | charger 350 kW | 730 | 550 | 1,000 | same | unsure |
| | megawatt charger | 680 | 430 | 1,200 | same | unsure |
| | whole site with grid and works, check only | 1,000 | | | Milence, 2025 | unsure |
| | upkeep, share of hardware a year | 2 % | 1.2 % | 3 % | ICCT | unsure |
| Port | shore power per MW, about 2022 money | 1.05 million | 0.5 million | 2.0 million | Dutch state report | one port |
| | plus per connection point | 0.55 million | | | same | one port |
| | running cost a year, grid fees charged by the template itself | 2.5 % | 2 % | | same (5.25 % with grid fees) | unsure |
| | power price, Netherlands 2030 / 2035 / 2040, EUR/MWh | 70 / 72 / 78 | 53 / 49 / 47 | 90 / 101 / 115 | Dutch outlook | sure |
| | e-methanol synthesis per MW of methanol, 2025 money | 1.65 million | half | one and a half | Danish catalogue, 69 MW | unsure |

Charger price holds a share of the grid connection: a template must not add that share twice. Switchgear prices rose 13 to 14 % since 2022, transformers 7.5 to 9 %.

## NREL, 31 December 2026

- **OUTAGE-DATA-7 (owner):** diesel set, well maintained: 0.94 % failed starts, 1,100 h until failure, 37 h repair; choice "poorly maintained": 1.65 % and 61 h.
- Taken as further values (checked): lowest load of a gas engine 25 %, planned outage 432 h a year (REopt). Not checked a second time: solar ageing 0.75 % a year median, 0.48 % in a cool climate; depot chargers used 18 to 19 % of installed power.
- Example weeks for hospital, office and warehouse (ComStock, CC BY 4.0) are US buildings; the hospital curve rests on 20 models and is not to be offered as typical.

- **LIBRARY-REGION-1 (owner):** US and Europe first, other regions later. A value from the other region is never used silently.

## US values and stand-ins (owner, 31 December 2026)

- LIBRARY-US-CO2-1: CO2 of US grid power, default without the 2024 power plant rule: 338 g/kWh in 2025, 262 / 203 / 204 in 2030 / 2040 / 2050 (EIA Annual Energy Outlook 2026, case "Alternative Electricity"). Low case: the agency's baseline with the rule, 249 / 122 / 145. This replaces "default" and "high" of the CO2 rows in us-table.md.
- LIBRARY-FALLBACK-1: a region's own value where one exists; otherwise a worldwide one, and the page says which region a value comes from.
- Gas and power prices for the US: us-table.md (default = the agency's baseline, low = high oil and gas supply, high = low oil and gas supply). "Power as paid" already contains grid charges; "wholesale plus grid charge" is the other way to enter the same cost. Never both.
- Euro values hold 1.13 USD per EUR for all years: fine for money of 2025, not for nominal euros.

## Values by region: the full table (31 December 2026, master 01dbd662)

`matrix.tsv` has one row per item and field (730): today, Europe, US, world, source of each, what a US site uses (`use_for_us`) and whether the row was checked. A cell that says it is held privately has a figure the coordinator keeps; ask, never guess it.

- Own US value 186 rows, European value as stand-in 425 (100 converted to USD), worldwide stand-in 22, nothing 97. LIBRARY-FALLBACK-1: the page names the region of every value.
- US defaults after the check (USD, without import duty): battery 4 h bought in 2027 300 per kWh (245 to 450, unsure); solar 5 to 20 MW 2,190 per kW AC, large plants 1,610; wind 2,096 per kW, from 50 MW.
- Import duties are a line of their own: solar cells and modules 15 % (Proclamation 11052, from 4 December 2026), Chinese batteries 25 % (notice of 2024; whether it still holds on 31 December 2026 was not read).
- The state cost factor applies to installation and civil work only.
- No source found: UPS price, electric chiller, connection cost of a large load. In Europe also missing: station housing, neutral point equipment, land, connection fee.
- Known limits: template values were compared by code difference, not template by template; the 100 converted rows start from today's library value, so convert again after the European value changes.
- **LIBRARY-US-DUTY-1 (owner, 31 December 2026):** the solar duty (15 %, about 0.08 USD/W AC) is on by default, the battery duty (25 %, up to 40 USD/kWh) is off; each is its own line with a switch.
- **LIBRARY-DANISH-1 (owner, 31 December 2026):** the price outlooks for gas, CO2 and power from the Danish Energy Agency's "Analyseforudsætninger til Energinet 2026" may be published, under the MIT licence, with the agency and the publication named on every value. Basis: the owner's phone call with the agency on 31 December 2026; no written confirmation on file yet. Covers these three series only, nothing else from the agency's sources (IEA, Bloomberg, exchanges).
