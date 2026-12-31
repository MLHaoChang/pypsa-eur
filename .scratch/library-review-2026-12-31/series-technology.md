# Time series for technology costs and performance (31 December 2026)

Files: `series-technology.tsv` (4,642 rows, sources that allow redistribution) and `series-technology-private.tsv` (227 rows, sources that restrict it; internal use only, keep out of the public repository). Columns: item | country or region | source | kind | release year | year | value | unit | money year | low | high | link | licence. The item is written "technology; quantity" (investment, fixed upkeep, efficiency, life). Every value was read from a file or page opened in this session; nothing is converted, so money years differ by source (see the money year column). Rows that give only a range have an empty value and filled low and high. Scripts that rebuild the files: `st_work/` (downloads in `st_dl/`).

## What exists, by source

| Source (release) | Region | Years | Items | Low/high | Licence | File or API for updates |
|---|---|---|---|---|---|---|
| Danish Energy Agency data sheets: power and heat v0019 (Aug 2026), storage v0011, fuels v0015 (Aug 2026) | Denmark, used for Europe | 2015 or 2020 to 2050, 5 to 10 year steps | all but chargers | yes, at two years per sheet | CC BY 4.0 (stated in the Intro sheet) | xlsx at fixed ens.dk/media/NNNN/download links, with a flat `alldata` sheet |
| DEA energy transport v0008 (Dec 2025) | Denmark, from German grid plan | 2025 to 2050 | lines, cables, transformers, compensation | plus or minus 30 % | CC BY 4.0 | PDF only, tables read from text |
| PyPSA technology-data v0.1.0 (2020), v0.4.0 (2022), v0.16.0 (Nov 2026) | Europe | 2020 to 2050, 5 year steps | all items incl. chargers, grid | none | code GPL-3.0; data follows each row's source (mostly DEA) | CSV per year on GitHub by tag; the best machine route |
| NREL ATB 2021 and 2025 v2 | United States | yearly, base year to 2050 | battery 2 h and 4 h, PV utility, commercial, residential, onshore, offshore, gas turbine, fuel cell | three scenarios | CC BY 4.0 (OpenEI) | one CSV per edition in a public S3 bucket |
| IRENA Renewable Power Generation Costs in 2024 (2025) | world, regions, countries | 2010 to 2024 | PV, onshore, offshore installed cost | 5th and 95th percentile | free use with acknowledgement | PDF opened; the data file (xlsx) returned 403 here |
| IRENA via Our World in Data | world and 12 countries | 2010 to 2025 | levelised cost of PV, onshore, offshore; module price | none | OWID CC BY 4.0 plus IRENA terms | CSV and metadata JSON per chart (stable URL) |
| Eurostat producer price index `sts_inpp_a` | EU27 | 2010 to 2025 | transformers, switchgear, cables, engines and turbines, cooling and heat pump equipment | none | reuse authorised with acknowledgement | JSON API |
| UK DESNZ Electricity Generation Costs 2023, Annex A | United Kingdom | 2025, 2030, 2035, 2040 | gas turbine, gas and diesel engine, onshore, offshore, PV | low, medium, high | Open Government Licence v3.0 | xlsx on gov.uk |
| European Hydrogen Observatory 2025 | Europe | 2025 only | alkaline and PEM electrolyser, by cost part | none | reproduction authorised with source | xlsx per year from the page |
| IEA Global Hydrogen Review 2025 | world, China | 2024, 2030 | electrolyser, truck fuel cell | ranges | "IEA. CC BY 4.0." on the pages | PDF only |
| IRENA outlooks 2017, 2019, 2020 | world | 2016 to 2050 | battery, onshore, offshore, PV, electrolyser | ranges | free use with acknowledgement | PDF |
| Private: EU Reference Scenario 2020 (PRIMES) | EU | 2020 to 2050 | PV, wind, gas, heat pump, electric boiler, electrolyser, battery, hydrogen storage | none | "© E3-Modelling", no licence in file | xlsx on CIRCABC |
| Private: Fraunhofer ISE 2018 and 2024 | Germany | 2018, 2024, 2035, 2045 | PV, wind, gas turbines, PV batteries | low, high | all rights reserved, personal use only | PDF |
| Private: Lazard 2025 and 2026 | United States | study year | PV, wind, gas, battery 2 h and 4 h | low, high | no copying or redistribution without written consent | PDF |
| Private: BloombergNEF press releases 2021 to 2025 | world | 2020 to 2025 | battery pack price | none | no reuse licence | web pages |
| Private: IEA Future of Hydrogen 2019 | world | 2019, 2030, long term | alkaline and PEM electrolyser | ranges | "IEA. All rights reserved." | PDF |
| Private: ICCT 2019 | United States | 2019 | fast chargers 50, 150, 350 kW | none | all rights reserved | PDF |

## Best default per item

| Item | Default for the outlook | Reason | History that exists |
|---|---|---|---|
| Battery, 2 h and 4 h | DEA storage v0011 parts (energy 65, power 84, other 130 kEUR2020 per MWh or MW in 2030) summed for the chosen hours; NREL ATB 2025 as the second line | DEA is European, CC BY, has bounds; ATB is the only open source that prints 2 h and 4 h directly (2030: 844 and 1,229 USD2023/kW, range 686 to 952 and 941 to 1,425) | pack price 2020 to 2025 (BNEF, private): 140, 132, 151, 139, 115, 108 USD/kWh; IRENA 2010 and 2024 project cost 2,571 and 192 USD/kWh (private, BNEF figure) |
| Utility PV | DEA v0019 (2025: 595, 2030: 556, 2050: 461 kEUR2025/MW_e; 2025 range 506 to 744) | newest (Aug 2026), European, bounds | IRENA world 2010 to 2024: 5,283 to 691 USD2024/kW; Europe 2015 1,759 and 2024 779 (524 to 1,312) |
| Rooftop and own-site PV | DEA v0019 commercial and industrial roof (2030: 647) | the size class a 10 to 100 MW site uses; household roof kept as its own row | NREL and Lazard only for the US; Fraunhofer 2018 and 2024 for Germany (private) |
| Onshore wind | DEA v0019 (2030: 1,147 kEUR2020/MW; 2020 range 872 to 1,308) | European, bounds | IRENA Europe 2010 2,859 and 2024 1,659 USD2024/kW; yearly cost of energy by country 2010 to 2025 |
| Offshore wind | DEA v0019 fixed AC (2025: 2,780, 2030: 2,393, 2050: 1,986 kEUR2020/MW; 2025 range 2,502 to 3,058) | updated 2025, split by part | IRENA Europe 2010 5,547 and 2024 3,389; Denmark, UK, Netherlands, Germany rows |
| Gas turbine, gas engine, diesel | DEA sheets 50, 51, 52 (2030: 362, 500, 468 kEUR2020/MW, with bounds); UK DESNZ as the country release | only open European source with bounds; note the sheets date from 2018 | none as cost per kW; Eurostat price index for engines and turbines 2010 to 2025 |
| Electrolyser, alkaline and PEM | DEA fuels v0015, 100 MW (alkaline 1,254 in 2025, 990 in 2030, 652 in 2050 EUR2025/kW; 2025 range 761 to 1,968; PEM 1,765, 1,250, 563) with the Hydrogen Observatory 2025 (2,075 and 2,196 EUR/kW) and IEA 2024 (2,000 to 2,600 USD/kW outside China) shown as measured points | newest, bounds, open; the measured points sit near DEA's upper bound and should be on the chart | Observatory 2025 only; IEA 2024 survey |
| Fuel cell | DEA sheets 11 and 12 (PEM CHP 2030: 1,170 kEUR2020/MW, 2020 range 1,170 to 1,701) | only open series with bounds | none |
| Heat pump, electric boiler | DEA v0019 sheets 40 and 41 (air source 10 MW: 1,071 in 2025, 967 in 2050 kEUR2025/MW heat; electric boiler 70, flat) | updated January 2026 | Eurostat price index for cooling and heat pump equipment only |
| Hydrogen storage | DEA storage sheets 151a and 151c (tanks 47.8 EUR2020/kWh in 2030, 22.3 in 2050) | only open series | none |
| Chargers | none open; technology-data rows come from a Fraunhofer ISE study (private file) | | ICCT 2019 hardware prices, US (private) |
| Transformers, cables, lines | DEA energy transport v0008 (transformer 380/110 kV 25.9 kEUR/MVA in 2025 to 17.3 in 2050; AC cable 4.51 to 3.75 kEUR/km/MW) for the path over time; today's price stays with the Swedish regulator list of the electrical review | only source with a path to 2050; it is for transmission sizes | Eurostat price index 2010 to 2025 (transformers, cables, switchgear) |

## Past outlooks against what happened (why the user should see more than one line)

- **Electrolysers got dearer, not cheaper.** technology-data v0.1.0 (2020, from DEA): 550 EUR2015/kW for 2030. EU Reference Scenario 2020: alkaline 600 EUR2015 per kW of hydrogen for 2030. IEA 2019: 400 to 850 USD/kW for 2030. Measured 2024: 2,000 to 2,600 USD/kW outside China (IEA 2025); Europe 2025: 2,075 EUR/kW (Observatory). technology-data v0.16.0 now says 1,886 EUR2025/kW for 2030.
- **Batteries in the US cost more than forecast.** NREL ATB 2021 gave a 4 h system 1,119 USD2019/kW for 2023 and 956 for 2025; ATB 2025 reports 1,851 USD2023/kW for 2023 and 1,397 for 2025. Pack prices kept falling (151 USD/kWh in 2022 to 108 in 2025), so the gap is in the rest of the project.
- **PV fell as fast as the optimistic end.** IRENA 2019: 340 to 834 USD2018/kW by 2030 from 1,210 in 2018. World average 2024: 691 USD2024/kW, inside the 2030 range six years early.
- **Onshore wind is on the 2019 path; offshore and US wind are not.** IRENA 2019: 800 to 1,350 USD2018/kW by 2030; world 2024: 1,041. ATB 2021 gave US onshore 1,171 USD2019/kW for 2025; ATB 2025 says 1,872 USD2023/kW. ATB offshore for 2025: 2,858 (2021 edition) against 6,058 (2025 edition).
- **Some catalogue lines never moved.** Onshore wind for 2030 is 1,036 EUR2015/kW in the 2020 compilation and 1,383 EUR2025/kW in the 2026 one: the ratio 1.34 is inflation alone. Fuel cell (1,100 to 1,469) and small gas CHP (1,400 to 1,870) likewise. A flat line across editions means "not updated", which a chart of editions makes visible.

## Gaps

- **Yearly installed cost of wind.** IRENA prints only 2010 and 2024 as numbers; the years between are figure labels. For PV the labels could be ordered because the cost falls every year (marked in the source column as less sure for 2011 to 2023); for onshore and offshore wind they could not, so only the end points are in the file. IRENA's data file has the series; its download returned 403 in this environment.
- **No measured cost history** for gas engines, turbines, diesel sets, fuel cells, heat pumps, electric boilers, hydrogen storage and chargers. What stands in for it: the Eurostat price index (a price trend, not a cost per kW) and older catalogue editions.
- **Chargers:** no open source for megawatt truck chargers, depot chargers or shore power; only car chargers, and those from sources that restrict reuse.
- **Transformers and cables below 220 kV:** the DEA path is for transmission equipment; no outlook for 11 to 132 kV was found.
- **Electrolyser history before 2024:** the Observatory files for 2022 to 2024 were not fetched; only 2025 was already downloaded.
- **Not reachable or not opened:** JRC publications site (connection reset; JRC figures appear only through technology-data's JRC-EU-TIMES electrolyser rows), IEA web pages and data products (403; only the PDFs on the IEA file store opened), LBNL (403), US EIA (403), NREL ATB 2019 (downloaded, not used: its dollar year could not be read from an open page).
- **Not done:** no conversion to one currency or money year; no check of each row against a second source; DEA sheets for industrial process heat not extracted; technology-data v0.4.0 keeps its PV rows in a money year its own config calls uncertain ("DEA takes for solar PV eur_year 2020").

## Licence limits

- **Free to ship in a product with attribution:** DEA (CC BY 4.0), NREL ATB (CC BY 4.0), UK DESNZ (OGL v3.0), Eurostat, IRENA's own figures, Our World in Data, Hydrogen Observatory, IEA reports marked CC BY 4.0. technology-data's code is GPL-3.0 and its README says the input data keep their own terms: 315 rows in the main file have an underlying source whose terms are not stated (older PyPSA assumptions, single papers); they are marked in the licence column and should be reviewed before shipping.
- **Private file, internal use only:** Lazard (no copying or redistribution without written consent), Fraunhofer ISE (personal use, no distribution), BloombergNEF (press releases about a paid survey, also when quoted by IRENA), IEA 2019 report (all rights reserved), EU Reference Scenario 2020 (© E3-Modelling, no licence in the file), ICCT, and technology-data rows whose source is IEA, private communication or Fraunhofer. Internal use here means reading and charting inside the organisation; none of these terms was found to allow putting the numbers into a public repository or a shipped library.
- IEA data products (World Energy Outlook cost tables, hydrogen project database) were not opened; they sit behind a login and carry their own terms.

## Notes for building the chart

- A series is one (item, region, source, release year); plot value with low and high as a band. Measured rows form the history line, study rows the outlook lines, and older release years show as thinner lines.
- Put money year and unit on the axis and convert at display time; the file keeps the source's own money.
- DEA's battery "specific investment per MWh" rises after 2030 because the unit's power-to-energy ratio changes; build 2 h and 4 h from the three parts instead.
- UK DESNZ values are rounded to 100 GBP/kW in the file and exclude pre-development and infrastructure cost (pre-development is given as its own row).
