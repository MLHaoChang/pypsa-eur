# Data centre, Expert reader (part 1)

Code read on current master (S/wt-master, 01dbd662b0, 31 December); design papers in S/wt-news/.scratch. Files: `project_templates/eh_templates.py` (build_eh_datacenter), `eh_datacenter/*.json`, `eh_datacenter_staged/*.json`, `models/flex_archetypes.py` (DataCentreLoadSpec, BackupSpec, CoolingPlantSpec, BessSpec), `gridspine/schema/island.py`, `services/solver/{island,island_fuel,battery_wear}.py`, `gridspine/static/frequency.py`, `services/campus_island_verdict.py`, `services/adequacy/{dc_backup,joint_unit_failures}.py`, `services/solver/{dc_curtailment,load_smoothing,reserve_products,firm_power,bess_roles}.py`. The general places of parameters are the other reader's job; this file holds what is special to a data centre.

## 1. Who I am

I have designed the supply of data centres for years: load flow, short circuit and protection in PowerFactory, backup and fuel in HOMER, cost and unit commitment in PLEXOS. I think in the chain grid, MV ring, transformer, UPS, PDU, rack, and in the sequence "grid lost, UPS carries, gensets start, close on the dead bus, load is picked up in blocks, chillers restart, grid returns, transfer back". I know Uptime Tier and N, N+1, 2N, ISO 8528-5 load acceptance, IEC 62040-3 UPS classes and ASHRAE hall temperature limits. I open GridSpine for the first time and look for my words.

## 2. What the site consists of today (template values)

- Buses: grid 132 kV (point of connection, fault level 250 MVA assumed), dc_mv 33 kV (220 MVA), it_bus 11 kV (tagged critical).
- Grid import 40 MW, efficiency 0.995. Site transformer 80 MW, 0.99 (a lossy link, not a transformer with impedance).
- Loads: IT about 36 MW flat; cooling 8 to 14 MW over the day; offices 0.4 to 1.6 MW. With a load specification: PUE 1.3 up to 20 °C, plus 0.02 per K, AI training profile, 75 % critical, redundancy N+1.
- Critical: the IT bus and the cooling load; offices are not.
- Existing: 4 gas gensets of 10 MW (gas 67.65 EUR per MWh of fuel, assumed; they run at 149 EUR per MWh of electricity; outage rate 3 %, repair 24 h), rooftop PV 4 MW, UPS battery 40 MW for 0.25 h.
- May be built: gensets up to 40 MW (unit 10 MW), battery up to 30 MW at 4 h (grid forming), smoothing battery up to 30 MW at 1 h (load side, grid following); on request CCGT, open-cycle gas turbine, fuel cell (SOFC or PEM).
- Staged: IT 12, 24, 36 MW in 2027, 2030, 2035; energised import 15 MW in 2027.

## 3. Parameters I expect, by my name for them

"Engine" = read by a calculation today. Default = the template's value and its tag.

### UPS and transfer

| Usual name | Where I look | Default today | Engine | Held today |
|---|---|---|---|---|
| UPS rating and autonomy (minutes at full load) | Network > UPS > Technical | 40 MW, 0.25 h (template) | yes | StorageUnit ups_battery, role load_side |
| Bridge time the UPS must hold | Studies > Faults and islanding > Requirements | 600 s (assumed) | yes | island_config requirements.bridge_s |
| UPS walk-in (ramp back onto the source) | Network > UPS > Technical | 15 s (assumed) | yes | island units.ups_battery.walk_in_s |
| UPS input frequency window | same | 2.0 Hz (assumed) | yes | f_window_hz |
| UPS goes to battery when the site islands | same | by control preset (grid following: yes) | yes | transfers_on_islanding |
| Which load each UPS feeds | same | it_load | yes | it_load |
| UPS and distribution loss | Network > UPS > Technical | 3 % (assumed) | yes | DataCentreLoadSpec.ups_distribution_loss_share |
| Power architecture (LV UPS, MV UPS, 800 V DC, solid-state transformer) | Network > General | ac | yes | architecture |
| Kind of transfer: break with UPS bridge, seamless, planned | Studies > Faults and islanding | ups_bridged | yes | requirements.scenarios |
| Transfer switch time (STS, ATS), open or closed transition, static bypass | Network > Switchgear | none | no | not found in the code |
| Re-transfer to the grid: delay, synchronising, soft unloading of gensets | Studies > Faults and islanding | none | no | not found |
| Redundancy of the power path: N, N+1, 2N | Limits > Reliability | N+1 | yes | DataCentreLoadSpec.redundancy |
| Distributed redundant, block redundant (catcher), 2(N+1), Uptime Tier by name | Limits > Reliability | none | no | only N, N+1, 2N exist |
| Share of the load that is critical | Inputs > Load | 75 % (assumed) | yes | critical_share |

### Backup generation and black start

| Usual name | Where I look | Default today | Engine | Held today |
|---|---|---|---|---|
| Genset start time, time to synchronise | Network > Genset > Technical | 10 s, 5 s (assumed) | yes | start_s, sync_s |
| Largest load step a genset accepts (ISO 8528-5) | same | 50 % of rating (assumed) | yes | load_step_max_pct |
| Load pickup sequence (block loading) | Studies > Faults and islanding | 11 blocks of 5 MW (assumed); staged 22 of 2.5 MW | yes | requirements.pickup_blocks |
| Minimum stable load | Network > Genset > Technical | 30 % (assumed) in the island data; 0 % in the dispatch | partly | island p_min_pu, Generator p_min_pu: two values for one thing |
| Minimum up and down time | same | 0 h | yes | min_up_time, min_down_time |
| Governor (droop or isochronous), droop | same | droop, 4 % | yes | governor, droop_pct |
| Inertia constant H, governor time constant | same | 1.5 s, 0.5 s (assumed) | yes | H_s, T_g_s |
| Ramp rate | same | 0.2 p.u. per s (assumed) | yes | ramp_pu_per_s |
| Excitation, saturated xd, rated power factor, neutral earthing | same | AVR with PMG, 2.0, 0.8, solid | yes | excitation, xd_sat, cos_phi_r, neutral_earthing |
| Subtransient reactance, x2, x0, earthing resistor, sustained fault current | same | none | yes when given | xd_pp, x2_pu, x0_pu, r_n_ohm, ik_sustained_pu |
| Spare gensets (N+k) | Limits > Reliability | 1 (assumed) | yes | genset_redundancy_n |
| Fails to start (probability per demand) | Network > Genset > Failures | none for a genset | partly | gensets carry outage rate 3 % and repair 24 h only; a "Fails to start" share exists for a battery's automatic overload control (relief_failure_on_demand); shares for several units failing from one cause exist (joint_unit_failures.py, from emergency diesel data of Idaho National Laboratory) |
| Battery that starts by itself when the connection is overloaded: watched connections, response time | Network > Battery > Technical | none | yes | relief_control, relief_protects, relief_response_s (reliability simulation only) |
| Fuel type, heat rate | Network > Genset > Technical | in the load specification: diesel, 2.8 MWh fuel per MWh; without one: gas at the efficiency of a new gas engine from the defaults pack 2026-12-25 | yes | GensetSpec; _genset_efficiency |
| Fuel price | Network > Genset > Cost | 67.65 EUR per MWh of gas, lower heating value (assumed, not a published price) | yes | ledger "gas price"; entered today as each genset's marginal cost |
| Unburnt methane of gas engines | Limits > CO2 | not counted: about 66 kg CO2-equivalent per MWh of electricity, beside about 417 kg CO2 | no | ledger row only |
| Fuel on site (hours the island must last) | Limits > Reliability | 24 h (assumed) | not for this template as built | fuel_autonomy_h: the check (island_fuel.py, exact across tanks, hours and load) runs when a genset is a link fed from a fuel bus with a store; the template's gensets are plain generators, so it reads "not checked" |
| Tank size | Network > Fuel store | none | yes when built | a store on the genset's fuel bus; the template has none |
| Time until the next fuel delivery | Limits > Reliability | none | shown only | fuel_delivery_h: "shown beside the hours the fuel lasts, never counted" |
| Gas pipeline holds during a grid outage | Limits > Reliability | not ticked | yes | fuel_pipeline_holds |
| Permitted running hours per year, test runs | Limits > Permits | none; 50 h per year for cost | partly | run_hours_cap_per_year, genset_run_hours_per_year |
| Start from a dead bus with block pickup | Studies > Faults and islanding | part of "break with UPS bridge" | yes | event E4 of the frequency study (gridspine/static/frequency.py); the words "black start" are not used |
| Black start unit by name, energising transformers and cables (inrush) | same | none | no | inrush data is only listed as "to be supplied" in the hand-over workbook for EMT |
| Battery instead of gensets | Network > Backup | genset; string 5 MW, 4 h, 600 s ride-through, depth of discharge 0.9, 12 test cycles per year | yes | BackupSpec (genset, bess, hybrid) |
| Battery ageing and augmentation | Network > Battery > Years | no fade, no augmentation | yes | BessSpec; the sizing also charges cell wear by use (battery_wear.py) |

### Cooling

| Usual name | Where I look | Default today | Engine | Held today |
|---|---|---|---|---|
| PUE at design, change with outdoor temperature | Inputs > Load | 1.3 up to 20 °C, 0.02 per K (assumed) | yes | pue_at_design, pue_temperature_slope_per_k, pue_design_temp_c |
| Outdoor temperature over the year | Inputs > Weather | mean 10 °C, season 9 K, day 5 K | yes | ambient_* |
| Chiller plant: capacity, COP and its curve, free cooling, fan power | Network > Cooling plant > Technical | dry; COP 5.0 up to 25 °C, minus 0.12 per K, lowest 2.0; free cooling below 12 °C | yes | CoolingPlantSpec (13 values, all in the list of the other reader) |
| Chilled water storage | same | 0 MWh thermal, loss 0.5 % per h | yes | storage_mwh_th |
| Water use and price | same | 1,800 l per MWh rejected, 2 EUR per m³ | yes | water_* |
| Cooling on the critical supply or not | Limits > Reliability | critical | yes | loads.eh_critical is set for cooling, the island data agrees; cooling still hangs on the 33 kV bus, not behind the UPS |
| Chiller restart time after a power loss | Network > Cooling plant > Technical | none | no | restart_time_h exists for process units only, and is display only |
| Time until the hall is too warm without cooling (thermal ride-through) | Limits > Reliability | none | no | not found |
| Pumps and fans on UPS during the transfer | Network > Cooling plant | none | no | not found |
| Cooling that may be cut: share, longest time, price | Inputs > Flexibility | 0 %, none, none | yes | curtailable_share, curtail_max_duration_h, curtailment_price_eur_per_mwh |

### Grid connection, contract limits, grid forming

| Usual name | Where I look | Default today | Engine | Held today |
|---|---|---|---|---|
| Agreed import capacity, by stage | Network > Grid connection | 40 MW; 15 MW in 2027 (staged) | yes | grid_import p_nom, eh_energization_mw |
| Firm or non-firm connection, curtailment hours per year, compensation | Inputs > Contracts | none | yes | ConnectionAgreement exists; the template sets none; three of its values have no place on screen (settings_known_gaps.txt) |
| Ramp limit at the connection | Limits > Grid code | 4 MW per minute (assumed, 10 % of 40 MW) | yes | ledger connection_ramp |
| Power oscillation limit (AI load) | Limits > Grid code | 1 % peak to peak, 0.1 to 2 Hz (assumed) | yes | ledger oscillation |
| Fault level and X/R at the connection | Network > Grid connection > Technical | 250 MVA (assumed; the ledger itself calls it very weak for 132 kV); X/R none | yes | eh_sk_mva, poc_xr |
| Power factor of each load; reactive limits of each generator | Network > Load, Genset > Technical | empty | yes | load_pf, q_max_mvar, q_min_mvar |
| Grid outage rate and duration | Network > Grid connection > Failures | supply from SAIDI 3.945 min per year (CEER); connection 0.2 %, 12 h (assumed, no source) | yes | ledger |
| Good and bad case of failures per year and repair hours | any unit > Failures | empty | yes | failures_per_year_good, _bad, repair_hours_good, _bad |
| Site transformer failure | Network > Transformer > Failures | 1 in 65 years, 1,178.5 h, no spare | yes | ledger |
| Grid forming battery: droop, filter time, current limit, share that must form the grid | Network > Battery > Technical | droop 4 %, 0.1 s, 1.2 p.u., margin 0.1 (assumed) | yes | island units.bess_new, gfm_margin |
| Frequency and RoCoF limits, in the transfer and in the island | Studies > Faults and islanding | 47.5 to 51.5 Hz, 1 Hz/s over 500 ms (assumed) | yes | frequency_limits, rocof_window_ms |
| Events judged | same | grid opens, load step, unit trip, start from a dead bus, PV loss, planned islanding | yes | E1 to E6 |
| Site losses held in the island; seconds each grid-forming battery can give its rating | same | none for this template | yes when given | island_loss_mw, battery_reserve_s |
| Smoothing battery filter (AI load swings, torsional bands) | Network > Battery > Control | low-pass, recovery 300 s, torsional shaping on | yes | models/load_smoothing.py |
| AI workload shape: ramp, checkpoints, oscillation | Inputs > Load | ramp 1 s, checkpoint every 1,800 s for 60 s, swing 10 % at 2 s | yes | AiWorkloadSpec |
| Reserve products from the backup battery (FCR, aFRR, mFRR) | Inputs > Markets | none | yes | reserve_products; backup energy is never committed |

### Availability and money

| Usual name | Where I look | Default today | Engine | Held today |
|---|---|---|---|---|
| Availability goal | Limits > Reliability | 3 h per year without supply (assumed); that is 99.966 % | yes | target_lole_h; no entry as "nines" or as Tier |
| Firm capacity rule (peak plus loss of k units) | Limits > Reliability | off | yes | firm_power_k, firm_power_availability_target |
| Operating reserve (share of load, PV, wind) | Limits > Reserve | off | yes | reserve_share_* |
| Value of lost load | Limits > Reliability | 5,000 EUR/MWh | yes | voll |
| SLA penalty per outage, service credits | Inputs > Contracts | none | no | not found |
| Carbon-free share, hourly matched | Limits > CO2 | none | yes | min_cfe_share |
| Network tariff | Inputs > Prices | 35 EUR/MWh 08 to 20 h, else 20 (synthetic); no demand charge | yes | commercial.import_tariff |
| Stress weeks | Studies > Reliability | heat wave 0.3 per year (load ×1.12, renewables ×0.85); dark still week 0.5 per year (×0.1) | yes | adequacy_stress_scenarios.json |

## 4. Jobs I would try first (first-click test)

1. Change the UPS autonomy from 15 to 5 minutes and see whether the bridge check still holds.
2. Set N+1 to 2N for the gensets, for all four at once.
3. Enter the load acceptance of my genset type (one step 60 %) and my pickup sequence of eight blocks.
4. State the fuel on site as 48 h and see the tank size that follows.
5. Put the chillers on the non-critical bus and give them a restart time of 10 minutes.
6. Switch the study from "break with UPS bridge" to "seamless" and compare cost and the binding limit.
7. Replace the genset fleet with battery strings and read the cost difference.
8. Enter the connection offer: 40 MW firm, 20 MW more non-firm with 200 h of curtailment per year.
9. Set the ramp limit of the network operator to 2 MW per minute and find the size of the smoothing battery.
10. Paste the genset data sheet (H, xd'', x2, x0) for all units from a table.
11. Find which value the engine used for the minimum load of a genset.
12. Ask for one result: frequency nadir at the loss of the grid, 2030, hour of the highest import.

Today: job 4 needs the gensets rebuilt as links with a fuel store first; job 5 has no restart time for a chiller; job 8 has a model but three of its values have no place on screen.

## 5. Results I expect, in depth

- Island transfer, per stage and hour: load step up and down, headroom, RoCoF, frequency nadir and quasi-steady frequency against the limits; which row binds and what one more MW of it costs.
- Pickup sequence: block, MW, time, the gensets online at each step, frequency dip per block.
- UPS: energy held against the bridge need per hour; lowest state of charge; hours in which the site could not island.
- Backup: firm genset MW against the critical peak; fuel burned in the sustained window; running hours and starts per unit; the largest unit lost.
- Reliability: hours without supply and energy not served per stage, split by cause (grid supply, connection, transformer, genset, battery); the same with and without maintenance; draws of the Monte Carlo as a table.
- Cooling: PUE per hour, free-cooling hours, chiller electricity, water per year, cooling cut (MWh, longest run).
- Grid code: ramp at the connection and oscillation against the limits per event window; short-circuit ratio; fault currents in the island against relay pickup.
- Money: cost of island capability and of seamless transfer as two figures; cost difference battery against genset backup; revenue from reserve products.
- Every chart with its table, every figure with year, hour and outage case, export to file.

## 6. What would mislead me

1. Fuel autonomy 24 h is shown as a requirement, but for the template as built the check reads "not checked" (gensets without a fuel store).
2. Cooling is critical, yet it is fed from the 33 kV bus with no UPS and no restart time: the model lets it run through a transfer that stops real chillers.
3. Minimum genset load has two values (30 % in the island data, 0 % in the dispatch).
4. The "site transformer" has no impedance, so a short-circuit or voltage result behind it needs the separate campus layout (deployment units), which is a second home for the same transformer.
5. The UPS battery is a 40 MW storage on the 11 kV IT bus: a diagram that draws it as one battery on a busbar hides that a real site has many UPS units at low voltage.
6. The template's gensets burn gas; the load specification's genset default is diesel at 2.8: the fuel must be one thing.
7. The time to the next fuel delivery can be entered but is never counted.
