<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A full year in every template (integrated design, issue 32): plan

22 December 2026, master 0f35efbb. No code yet. "Measured" = run for this plan on 4 shared cores with made-up year series (below); sizes in the tables are not results.

## In short

1. **A project carries its year as data.** Each template ships one hourly year per series beside its week. The user can load their own.
2. **One function turns the project's week (or window) into the year.** It knows no template. A series it has no year for stops it, by name; it never repeats a week.
3. **One reader says what the hours stand for**, by comparing the weeks. It refuses the word for a copied week, also when 8,760 copied hours are given.
4. **The week stays the start** (seconds). The year is a choice in the project, and what the final run takes.
5. One year of weather and price from the same year, 2024, so that cold, still days and high prices fall together.

## Where the year comes from

One source year for everything: 2024, 29 February dropped, hour of the year kept, dated to the template's year. Weekdays are those of 2024 in every series, so load and price fit.

| Series | Source | State |
|---|---|---|
| Wind, sun, air temperature | NASA POWER hourly (MERRA-2, SYN1deg), one file per reference point, fetched once by a script and kept in the repository like the prices | tried: 8,784 h, no gap. CC BY 4.0 ([AWS open data registry](https://registry.opendata.aws/nasa-power/), managed by NASA, read 22 December): "no restrictions on the use, access, and/or download", with a request to cite. Source, licence, version and date stand beside the series. Second source: Deutscher Wetterdienst stations, CC BY 4.0 |
| Wind power from speed | 50 m to hub height (exponent 1/7), power curve of the library's V90 | assumed, stated |
| Solar power from irradiation | horizontal irradiation, module temperature, inverter | assumed, stated |
| Wholesale price | SMARD DE-LU 2024 (CC BY 4.0), already in the repository for the hybrid plant | sourced |
| Cooling of the data centre | the app's PUE rule on the air temperature of the same year | temperature sourced, rule assumed |
| Households, hospital, offices, services | the app's load shape on the 2024 calendar, times a course over the year. Proposed for the course: weekly means of Germany's metered consumption 2024 (SMARD, as the price) | course sourced, but a country's and not a site's; shape **assumed** |
| IT and process load | no sourced course over the year found. Constant where the site runs constantly; else the shape repeats and the template says it does not get the word until a year is loaded | assumed |
| Hydrogen, ammonia and ore feed, delivery schedule | constant, or the template's own schedule | assumed, as today |

PVGIS was the first choice (solar power directly) and is offline until 4 January; Open-Meteo refused by its daily limit. The atlite source of the app needs a download per site and stays the way for a user's own location.

Capacity factors of the wind for the three points tried (V90, 105 m): inland 51.2 N 10.4 E 0.32, coast 53.6 N 8.5 E 0.47, sea 54.2 N 7.9 E 0.59; the stillest 14 days 0.08, 0.19 and 0.24.

## Template by template

| Template | Series that change over the year | What to add | Staged |
|---|---|---|---|
| Data centre | IT load, cooling, offices, roof solar, price | five series, inland point. With a `dc_load` body the app's own profile writes any hours already; it runs again on the year | per period: the week's scale of the period on the year |
| Microgrid | solar, wind, households, hospital | four series, sea or coast point (today's week has 0.33: which point is a question to GK A2) | as above |
| Hydrogen | wind, solar, price, process load | four series; offtake constant | as above |
| Ammonia | as hydrogen; purchase price per period | builds on the staged hydrogen hub, so it inherits its series; tanks become seasonal | as above |
| Concentrator | solar, price, import cap in 2027, ships | the builder has a full year (`time_base="year"`); its own series go into the same file and its slice becomes the window | as above |
| Hybrid plant | all | nothing to convert. Its wind and solar are made up while its price can be observed; moves to the 2024 weather in the last slice | - |
| Own site (`eh_site`) | load profile, solar, price | same file, from the entered load profile | as above |

**The concentrator's builder** cuts its window from a year inside the builder, so it works only for an unedited template. What is shared: `stage_network`'s base, `year_snapshots`, `window_snapshots` and the commitment rule for a year in `process_uc`. The proof of the new function is the concentrator: its window turned into a year must equal `time_base="year"` in every table.

## The parts

**`services/year_basis.py`: what the hours stand for.** `read(n, prices)` gives hours, scaled or not, and per series and period: constant, a year, or repeated.
- Repeated, by the number of different weeks among the 52 (proposed, question 1): the series changes, and has **fewer than 12 different weeks**. Two weeks are equal when no hour differs by more than 0.1 % of the series' peak. So 52 copies (1), four sampled weeks (4) and copies with a few holidays (3) are refused; a table by month and day type passes.
- Counted on the app's own shapes for 2024: households, two shifts and car charging 1 of 52; two shifts with three holidays 3; library two-shift table 6, library office table 11; data centre on the made-up temperature 18; ComStock office (sourced) 23; offices 28; heat 52.
- **What the count misses:** households times a smooth course have 52 different weeks but one shape. The reader reports this beside the series ("one weekly shape, level changes"); it does not refuse by itself.
- Not repeated: a constant. Also a delivery schedule whose interval the site states (`delivery_interval_h`).
- A week stands for the year only when every series is constant and nothing has a date: no maintenance window, no tariff by month, no dated import cap.
- A real load that is the same every week is refused too, and named. The user can load a year, but cannot declare it away.
- `year_snapshots` and `window_snapshots` move here; `eh_site` keeps its names.
- Feeds `TimeBasis` of #3098, which today accepts 8,760 copied hours as unscaled. Slice 1 adds `repeated_series: tuple[str, ...]`, agreed with P0 (6): required, without a default, so a run that never looked cannot pass for one that found nothing. It raises `SCHEMA_VERSION`, builds on #3119 and refuses the word in `Result._check_validated`. #3098 does not wait.

**`services/model_year.py`: the change.** `to_year(n, year)` gives a new network: 8,760 hours per period, every weight 1, periods and their weights, sizes and tables as they were.
- Per series, in this order: a year the user loaded; a series its owner can write for any hours (`dc_load`); the project's `year_series` file; constant within the period, extended. Else it stops and lists every series without a year.
- A series the user changed on the week: scaled by one factor, the year takes that factor; changed in shape, it stops and asks for a year. Never silently the template's.
- Leap years, gaps and other steps are refused by `year_snapshots`.
- `to_week` brings the first look back from what the project started with.

**`year_series.csv` and `year_series.json` in the project:** hours and values; source, terms, reference point, assumed or not, digest of the week's series it belongs to. In the project's file table, so copies, bundles, undo and fingerprints carry it. No template name in any engine: the builders write the file.

## Who reads a week today

| Reader | On a year | Work |
|---|---|---|
| Energy and cost weights | sum is one year per period either way | test only |
| Stores | cyclic over the year instead of the week; the seasonal store appears | test; the table says what it changes |
| Reliability draws | stores start full once a year, not every week; repairs longer than a week (1,178.5 h in #3101) fit into the hours | #3101's check compares the repair with 8,760 weighted hours. It must use the modelled hours: slice 1, if GK A2 agrees |
| Maintenance windows | placed by the hour of the year; on the July week most never happened | test |
| Tariffs, demand charges | twelve months instead of one | test against a hand count |
| Unit commitment | the plan is a plain LP on a year and a window, by marker only; checked in 4 weeks per period | the marker is the hours, not the template. Ammonia loses commitment in its plan: stated |
| Sizing loop | inner rounds on linked days exist for a year | test; time below |
| Campus hours, load flow | hour = position in the period, no limit | time below |
| Assistant's figures | `MAX_SNAPSHOTS` 512 refuses a year | keep the refusal, say why; own issue |
| Report and ledger sentences ("one representative week") | written per template | per time basis, from the reader |
| Results workbook, charts | 26,280 rows on a staged site | measure; daily steps exist |

## Time and memory (measured)

| Template, one solve | Week | Year | Memory, year |
|---|---|---|---|
| Microgrid | 3 s | 8 s | 1.0 GB |
| Hydrogen | 3 s | 49 s | 1.1 GB |
| Data centre | 3 s | 14 s | 1.2 GB |
| Data centre, staged | 6 s | 29 min | 3.0 GB |
| Microgrid, staged | 20 s | 1 h 16 min | 5.3 GB |
| Hydrogen, staged | 5 s | 1 h 46 min | 3.0 GB |
| Ammonia, staged | 38 s | still running | 3.0 GB so far |
| Concentrator | not run | still running; its ledger states 20 min | 2.6 GB (ledger) |
| Hybrid plant | already a year | not measured yet | |

Every finished run ended optimal. The staged years ran two at a time on the 4 cores with interior point, so each is slower than it would be alone. The single templates ran with the default method.

Reliability on a year: 2,000 draws take 0.9 s (data centre, 0.5 GB) and 4.1 s (staged microgrid, three periods, 1.0 GB). Hourly load flow of the drafted campus: 20 to 38 ms an hour, so 3 to 6 minutes a period on one core. The load flows of the outage states (issue 07) come on top; the spec's estimate already counts a year's hours. **The staged solve is the long part.** One staged year takes up to 1 h 46 min, so 24 h holds about 13 such solves and nothing else. The full year is therefore solved only for the baseline and to confirm the chosen design, not in every round. Budget: at most six staged full-year solves in 24 h, a larger design after the confirmation counted. Slice 5 measures the whole loop on the staged hydrogen site. One staged solve alone on the 4 cores is measured before slice 3.

Interior point is used for a staged year: I stopped dual simplex on the four staged templates because it was too slow. The choice follows the number of hours, not the template.

## Slices, one PR each

| | Content | Files | Review |
|---|---|---|---|
| 1 | The reader, with the repeated week, and the repair check | `services/year_basis.py`, `eh_site.py` (names only), `eh_study.py`, tests | GK A2, second pass |
| 2 | `to_year`, `to_week`, the project's file; proof on the concentrator | `services/model_year.py`, `project_contents.py`, `eh_concentrator.py`, solver choice in `solver_service.py`, tests | GK A2, second pass |
| 3 | Weather 2024 and the first templates: data centre, single and staged | `project_templates/year_sources/` (data, fetch script), `year_series.py`, `eh_templates.py`, ledger | GK A2 |
| 4 | Choice on screen: "Quick look (one week)" and "Full year"; which one a figure comes from; load your own year | `routers/network_time_axis.py`, chat tool fragment, Guided run card, Expert snapshots | GK A2, UX |
| 5 | Microgrid and hydrogen, single and staged | `eh_templates.py`, `eh_staged_hubs.py` | GK A2 |
| 6 | Ammonia, concentrator, hybrid plant and own site on the 2024 weather | `eh_ammonia.py`, `eh_concentrator.py`, `eh_ipp.py`, `eh_site.py` | GK A2 |

Slice 1 is built on #3101 and #3111, which touch the same files. The final run (issue 11) calls `to_year` on its frozen copy; nothing else is needed there. 3, 5 and 6 each carry the table week against year (sizes, cost, shortfall). It is made after REAL-RATE-1 is on master and goes to the owner before the merge. Based on #3096 and #3101 once merged.

## Tests, each with a mutant

- 52 copies of a week as 8,760 hours refuse the word; so do 13 copies of four weeks, and 52 copies with one changed holiday week.
- Constant load, no weather, no price: the week does not refuse. The same with one maintenance window: it refuses.
- One changed hour changes the fingerprint and marks the result out of date.
- Concentrator: window to year equals the builder's year, bit for bit.
- Every template: the energy of each load over the year, per period, is its series' sum; no weight other than 1; no series repeated.
- A series without a year stops the change and leaves the project as it was.
- Week, year, week gives the first network back.

## Questions to GK A2

1. When does a series count as repeated? Proposed: fewer than 12 different weeks of 52 (rule and counts above). Is 12 right; is a load that is truly the same every week rightly refused; and is one weekly shape with a changing level enough for the word, or only a note?
2. Repairs against modelled hours: a note on the week, since a refusal would block both data centres?
3. The microgrid's point: coast (0.47) or sea (0.59), both above today's 0.33?
4. Does a load shape marked assumed, on a real calendar with real temperature, keep the word open? Issue 32, condition 3 says yes.

## Left out

Several weather years. A staged site has the same weather year in every period; that is said beside the figures. "One weather year" goes to GK A2 and UX (68) for the fixed list beside the word.
