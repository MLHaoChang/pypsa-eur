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
- **LIBRARY-FAILURES-1:** breaker 100 to 150 kV 0.0029 faults a year, cable 0.33 per 100 km a year; hospital backup within 15 s (0.5 s where life is at risk) and 200 h of fuel, hospitals only. Transformer stays at one fault in 65 years.
- Every change shows old value, new value, source and effect on the ten templates to the owner before it goes live.
- Never beside the engine price a second time: the 890 holds the connections, so a template must not add them again.
