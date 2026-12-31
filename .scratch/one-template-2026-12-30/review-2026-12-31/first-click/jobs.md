# 25 first-click jobs for the Expert reader (phase 1, written before any page of the design was opened)

Written by a reader who knows PLEXOS, HOMER and PowerFactory and has not seen this tool's pages.
Sources read: backend code and gridspine of `wt-news`, `functions.tsv`, `feature-map.md`, the Expert section of `personas.md`.
Not read: `uxexpert`, `uxwalk`, `tplpics`, `design-rules.md`, `spec.md`.
One bias to know: `feature-map.md` names the Expert sections of the new design in its third column, and I have seen that table.

Each job is in the trade's words. "Where I would look" is my guess from the other tools, fixed now, so that phase 2 can compare it with my first click.
Pass per job: first click lands in the right section, the target is at most three clicks away, no name needs asking.

| # | Job, as I would say it | Where I would look first (from the tools I know) | Engine value behind it |
|---|---|---|---|
| 1 | Set the tap changer of the 132/33 kV transformer: on-load, HV side, ±8 steps of 1.25 %, neutral at 0. | Network, the transformer, its type data, tap changer (PowerFactory: type, Load Flow page, Tap Changer). | `tap.changer/side/min/max/neutral/step_percent`, `pos` |
| 2 | Change the short-circuit impedance of that transformer to uk = 12.5 %, and the copper losses. | Same transformer, type, basic data. Not under a study. | `vk_percent`, `vkr_percent` (`Transformer.x`, `r`) |
| 3 | Enter the fault level of the upstream grid: Sk'' max and min, and X/R. | Network, external grid / grid connection, short-circuit data. | `pcc.sk_max_mva`, `sk_min_mva`, `rx_max`, `rx_min` |
| 4 | Set the solver's MIP gap to 0.5 % and a time limit of 30 minutes. | Solver settings (PLEXOS: Performance). | `mip_gap`, `mip_time_limit_s` |
| 5 | Give genset G2 a forced outage rate of 3 % and an MTTR of 48 h. | The generator's own properties, reliability group. | `outage_rate_value`, `outage_rate_basis`, `mttr_hours` |
| 6 | Set the forced outage rate of all gensets at once to 2 %. | A table of generators with that column, fill down; or a file. | same, many rows |
| 7 | Limit the ramp rate of the gas engine to 20 % of rating per minute, up and down. | Generator properties, operation / unit commitment group. | `ramp_limit_up`, `ramp_limit_down` (stored per hour) |
| 8 | Set min stable level, min up time and min down time, and start cost of a unit. | Same group as the ramp rate. | `p_min_pu`, `min_up_time`, `min_down_time`, `start_up_cost`, `committable` |
| 9 | Make the load stage-dependent: 40 MW in 2027, 80 MW in 2030, 120 MW in 2033. | The load (or demand section), per stage / expansion stage. | `load_scalers`, IT MW per phase, `load_growth_pct_per_year` |
| 10 | Set a peak shaving limit at the grid connection: no more than 60 MW import, and state the demand charge. | Grid connection: purchase capacity; demand rate under the tariff (HOMER: Grid). | `connection.import_cap_mw`, `demand_items`, `initial_peak_lower_bound` |
| 11 | Raise the connection capacity with the stages: 50 MW now, 100 MW from 2030. | Grid connection, per stage. | connection capacity per period (F08) |
| 12 | Set the electrolyser's minimum load to 20 %, its efficiency and its ramp rate. | The electrolyser's properties. | `Link.p_min_pu`, `efficiency`, `ramp_limit_up/down` |
| 13 | Set the battery's round-trip efficiency, min and max SoC and initial SoC. | The battery's properties. | `efficiency_store/dispatch`, `e_min_pu/e_max_pu`, `state_of_charge_initial` |
| 14 | Hold operating reserve of 10 % of load and 25 % of solar output; add a spinning reserve product with a 10-minute timeframe. | Reserves (PLEXOS: Reserve class; HOMER: Constraints). | `reserve_share_load/pv`, `reserve_spinning_response_min`, reserve products |
| 15 | Define an N-1 contingency: loss of transformer T1; and make the sizing respect it. | Contingencies / security constraints. | `sclopf*`, `contingency_scenarios`, `run.n_minus_1` |
| 16 | Set the discount rate (WACC), inflation and project lifetime. | Economics / finance. One place. | `discount_rate`, `inflation_rate`, `default_lifetime` |
| 17 | Choose the grid code and give the power factor the connection agreement asks for at the PCC. | Grid code / connection requirements. | `grid_code`, `run.pf` |
| 18 | Replace a wind profile with my own hourly capacity factors from a CSV. | Time series / data files, bound to the unit's rating property. | `p_max_pu` series |
| 19 | Plan a maintenance outage of genset G1, weeks 14 to 16. | The unit's reliability data, or a maintenance schedule. | maintenance windows |
| 20 | Chart the loading of transformer T1 during the outage of T2, in 2030, over the hours of the year. | Results: pick element, quantity (loading %), contingency, year; plot. | F23, contingency results |
| 21 | Show that as a duration curve. | Same plot, switch to duration curve. | G29 (chronological / duration / monthly) |
| 22 | Show the marginal prices (shadow prices) per bus and hour. | Results, prices. | G25, LP dual |
| 23 | Export the hourly results of all units to CSV or Excel. | Results, export. | CSVs, results workbook |
| 24 | Compare two scenarios: capacity built, cost and unserved energy side by side. | Scenarios, compare; or results, compare. | compare study |
| 25 | See the engine's log of the last run, and find out why the second genset was built (which constraint binds). | Run / calculation: log or output window; results: diagnostics, shadow prices. | log stream, "why" explanation, objective decomposition |

## The required jobs and their numbers

set tap changer steps 1 · solver gap and time limit 4 · forced outage rate of one unit 5 and of all 6 · ramp limit 7 · stage-dependent load 9 · peak shaving limit at the grid connection 10 · short-circuit impedance 2 · one chart of a transformer's loading in one outage in one year 20 · duration curve 21 · marginal prices 22 · export hourly results 23 · compare two scenarios 24 · engine's log 25 · why a unit was built 25

## Names I will ask for by the trade's word, to see whether the page understands them

uk %, vector group, OLTC, Sk'', X/R, FOR, MTTR, min stable level, heat rate, VO&M, FO&M, build cost, WACC, VoLL, LOLE, EENS, unserved energy, planning reserve margin, spinning reserve, LMP / shadow price, purchase capacity, demand rate, sellback rate, look-ahead, MIP gap, expansion stage, operation scenario, study case, contingency, duration curve.

## What I already expect to trip over (from the code, before seeing the design)

- A transformer has two homes in the engine: the PyPSA element (`x` in pu, `tap_ratio`, `tap_position`) and the campus electrical file (`vk_percent`, `tap` block, vector group). I will look for one transformer card that holds both.
- Ramp limits are stored as a share of rating per hour; the trade gives MW/min.
- Catalogue names such as "Running cost" (VO&M), "Let the optimiser size it" (expansion candidate), "Usable share of rating" (max loading), "Allowed shortfall" (LOLE target) are not the trade's names.
- Battery defaults, checked on master 01dbd662b0 (31 Dec), still differ by the way a battery is added:
  - API schema `models/schemas.py:529-534`: 6 h, efficiencies 0.9, cyclic on, initial SoC 0.5 **MWh** (not 50 %). `routers/network.py:454-457` writes these whenever a field is not sent.
  - Creation form `frontend/src/layout/CreationForm.tsx:83-90`: sends 4 h and 0.95 / 0.95; cyclic and SoC not sent, so on and 0.5 MWh.
  - Quick add `frontend/src/layout/PropertiesPanel.tsx:1314`: sends 6 h only; the rest from the schema.
  - Assistant `services/chat_tools.py:1000-1031`: same schema and route, so 6 h, 0.9, on, 0.5 MWh unless it states a value.
  - Templates `project_templates/*.py` (for example `eh_site.py:642-677`): state hours, 0.94-0.95 and cyclic on; SoC stays PyPSA's 0.
  - File (workbook, netCDF): a blank cell takes PyPSA's own 1 h, 1.0, cyclic off, 0 MWh.
  - Catalogue `services/asset_schema/catalogue.py:122-127`: shows PyPSA's 1 h / 0 / off as "default", "shown, never written". It is no way of adding; it is a label that disagrees with what the API writes.
  - While cyclic is on, the initial SoC is ignored (`services/validation_service.py:1507`).
- Engine settings with no screen today: fast and spinning reserve times, `prm_*`, `process_uc`, `envelope_floors`, `lf_time_base`. The design has to give each a home.
- Not offered at all, and a PLEXOS user will look: initial hours up/down, start-up and shut-down ramps, quadratic heat rate, max build rate, shutdown cost on links.
- MIP gap and time limit only act when a unit is committable; a page should say so.

## Sources for the trade names and sections in `expected.tsv`

- PLEXOS help, Generator property index (Forced Outage Rate, Mean Time to Repair default 24 h, Max Ramp Up in MW/min, Min Stable Level): https://portal.energyexemplar.com/help/plexos/Index.Generator.html
- HOMER Pro manual, grid purchase and sale capacities and demand rates (purchase capacity is the peak-shaving variable): https://support.ul-renewables.com/homer-manual-pro/purchase_and_sale_capacities.html and https://support.ul-renewables.com/homer-manual-pro/demand_rates.html
- pandapower transformer element, for `vk_percent`, `vkr_percent`, `pfe_kw`, `i0_percent`, tap columns: https://pandapower.readthedocs.io/en/v3.3.0/elements/trafo.html
- PowerFactory names (uk, tap changer on the type's Load Flow page, external grid Sk'' and R/X, Variations and Expansion Stages, Operation Scenarios, Study Case, Contingency Analysis, Output Window) and the PLEXOS Performance names (MIP Relative Gap, MIP Max Time) are from my memory of the manuals; the web search did not return those pages, so they are unverified here.
- Engine side: `pypsa-gui/backend/models/schemas.py` (component and solver defaults), `services/asset_schema` (the 302-entry catalogue, dumped to `_cat.tsv`), `services/asset_schema/not_offered.py`, `gridspine/ingest/campus.py`, `gridspine/schema/transformer.py`, `gridspine/schema/island.py`, `gridspine/templates/data/campus_assets.yaml`, `models/finance.py`, `routers/campus_electrical.py`.
- "Engine reads" is taken from the catalogue's function tags and the code named above. I did not trace every value into the solver.
