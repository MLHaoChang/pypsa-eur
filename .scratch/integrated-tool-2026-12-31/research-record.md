# Record of research and reviews

Rule ORCHESTRATE-ONLY-1 (owner, 31 December 2026): researchers and reviewers read the sources; the coordinator hands out the work, reads their short reports, and puts each result into its place in the plan. One row per question. A row is closed only when its result stands in a task, a decision or a design rule. Data under a restricted licence is named here, never copied here.

How it works:
1. The coordinator writes the question, the reader and the place where the answer will go.
2. The researcher writes the full result to files and reports in under 250 words.
3. A second reader checks the values against their sources.
4. The coordinator writes the outcome into the task named below and closes the row. An uploaded file goes to a researcher unopened, unless one look is needed to route it.

| # | Question | Who | State | Goes to |
|---|---|---|---|---|
| R1 | Are today's library values right (six groups)? | six researchers, one checker | done, checked | decisions.md of the library review, tasks 76 and 77 |
| R2 | IEA model documentation 2026 and three IEA data files, by library section | researcher src-iea | done, checked; owner decided | tasks 76 and 77; data files are check values only (non-commercial licence) |
| R3 | TYNDP and other EU datasets: costs, demand, weather, plant failures | researcher src-tyndp | done except the JRC (its sites are down until 4 January), licence and gas 2035 checked (CC BY 4.0; 30.3 EUR per MWh), rest checked; owner decided | tasks 76 and 77 |
| R4 | Cost and price outlooks of agencies, consultancies, papers | researcher src-outlooks | done, 549 values, checked; owner decided | tasks 76 to 79 |
| R5 | Load curves, split of a site's load, failures, what must stay on | researcher src-loads | done, checked: 8 of 15 main values hold, 7 with a correction | example curves and load split (LOAD-CURVE-1, LOAD-SPLIT-1), failure values |
| R6 | CO2 of grid power by country and year; the data centre template assumes 0.35 / 0.30 / 0.22 t/MWh without a source | in R2 | first values found (country figures from Ember), checked; owner decided | task 77, before and after table to the owner |
| R7 | Independent check of R2 to R6 | library checker | done; owner decided on battery, electrolyser, gas engine, failures | decisions.md, tasks 76 and 77 |
| R8 | New design against the owner's remarks and both personas | Guided reader, Expert reader | Expert done: five serious points, being fixed; Guided done: close, five faults, being fixed; third reader: 39 of 505 functions without a place, being added | review-2026-12-31/checklist.md, then the design rules and the page orders |
| R9 | Five open parts of the switch model | the builder who wrote it | done: `.scratch/switches-leftover/open-parts.md` | five new tasks after the redraw. Coordinator: equipment added in Guided changes the one model of the site, network and campus file together (GUIDED-NETWORK-1, ONE-PLAN-1), never the campus file only. Overloaded cable without a mark: charged with a note (CABLE-NEW-2) |
| R10 | Load curves nobody publishes openly: port, European hospital, desalination, electrolyser, ammonia, concentrator | open | none found in R5 | these templates get a curve built from working hours, marked assumed; the user is asked to upload |
| R11 | JRC datasets (technology costs, industry demand, load profiles) | open | read after 4 January, when the sites are back | tasks 76 and 77 |
| R12 | Gaps of R4: price of transformers and switchgear, chargers for heavy trucks, shore power, power price outlooks, BCG, RMI, Hydrogen Europe, Getting to Zero | researcher src-gaps | done, checked (6 hold, 4 with a correction); open: shore power by part, capture on engines below 50 MW, Danish and 2050 power prices | tasks 76 and 77 |
| R13 | CSIRO GenCost 2025-26 (uploaded by the owner): batteries, gas and hydrogen engines to 2055 | researcher src-outlooks | done: supports battery 4 h, higher for battery 2 h and gas engine, lower for the electrolyser; decided values stay | check of the decided values, paths over the years |
| R14 | McKinsey Global Energy Perspective 2026 (uploaded by the owner) | researcher src-outlooks | done: internal use only, nothing of it goes into the tool or this repository; no decided value contradicted. Growth cases for data centre load need an open source (IEA or national agencies) | check of the decided values; growth cases for data centre load |
| R15 | Growth of data centre load, open sources; stages of one site | researcher src-loads | done, not checked a second time; no source states building in fixed blocks | task 46 (growth examples) |
| R16 | Further NREL sources worth adding (owner's question) | researcher src-outlooks | both rounds done; five main values checked, owner decided the diesel sets (OUTAGE-DATA-7) | tasks 76 and 77 |
| R17 | US values: prices, grid CO2, costs, grid rules, failures, finance; what changes with the region in the model | researcher src-us | done and checked, 31 December | library builder (tasks 76, 77) |
| R18 | US power by region: regional wholesale prices, capacity and delivery charges, state prices after 2020 | running since 31 December, 05:45Z | done and checked, 31 December: src-usp.tsv | library builder (tasks 76, 77) |
| R19 | US prices of equipment: transformers, switchgear, engines, electrolysers, batteries, solar, wind, with import duties | running since 31 December, 05:45Z | done and checked, 31 December: src-use.tsv; no US price for UPS, chiller, breaker | library builder (tasks 76, 77) |
| R20 | US outages by state, sun and wind by region, load curves | running since 31 December, 05:45Z | done and checked, 31 December: src-usr.tsv | library builder (tasks 76, 77) |
| R21 | Table of every library value by region (US, Europe, worldwide) with the best value or a worldwide stand-in (LIBRARY-FALLBACK-1) | running since 31 December, 05:45Z | done, 31 December: matrix.tsv, 730 rows; checked per row | library builder (tasks 76, 77) |
