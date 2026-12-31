# Microgrid and island, Expert reader (part 1)

Code read on current master (S/wt-master, 01dbd662b0, 31 December); design papers in S/wt-news/.scratch. Files: `project_templates/eh_templates.py` (build_eh_microgrid), `eh_staged_hubs.py`, `eh_microgrid/*.json`, `eh_microgrid_staged/*.json`, `gridspine/schema/island.py`, `services/solver/{island,island_fuel,battery_wear,operating_reserve,renewable_fraction,scuc,contingency_dispatch}.py`, `gridspine/static/frequency.py`, `models/schemas.py` (SolverConfig). There is one template, "Island microgrid". A campus microgrid with a grid connection is the same template with the tie closed; part A is about that use, part B about the island that is never connected.

## 1. Who I am

I have sized microgrids in HOMER for years (diesel, PV, wind, battery; dispatch strategy, operating reserve, renewable fraction, fuel curve), checked them in PowerFactory (load flow, fault level with the diesels off, frequency after a unit trip) and costed larger ones in PLEXOS. On a campus I think of the point of common coupling, planned and unplanned islanding and resynchronising. On an island I think of diesel-off hours, spinning reserve, minimum diesel load, the fuel ship, and which feeders are shed first.

## 2. What the site consists of today (template values)

- Buses: mainland 33 kV (point of connection), island 11 kV (fault level 45 MVA, inverter capacity 20 MVA), hospital 11 kV (critical).
- Subsea tie 20 MW, efficiency 0.97, normally open (availability 0). Mainland energy 110 EUR/MWh.
- Hospital feeder 10 MW, 0.98, 1 km buried cable (1.95 h per year out, from survey averages).
- Existing: PV 12 MW, wind 6 MW, 3 diesels of 3 MW (260 EUR/MWh of electricity for fuel and upkeep, synthetic; efficiency 35 % from the defaults pack 2026-12-25, used for fuel and CO2 only; outage 5 %, repair 48 h), battery 6 MW for 4 h (efficiency 0.94 each way).
- May be built: diesel up to 12 MW (unit 3 MW), battery up to 15 MW at 4 h. No new PV or wind in the single-stage version; the staged one adds PV and wind per stage.
- Loads: residential 3.5 to 7.5 MW, peak at 19 h; hospital 1.5 MW ± 0.2. Staged: residential ×1.0, 1.2, 1.4 and hospital ×1.0, 1.1, 1.2 in 2027, 2030, 2035.
- Time: one representative week of 168 h, weighted to a year. Not 8,760 h.

## 3. Parameters I expect, by my name for them

### Both uses: generation, reserve, grid forming

| Usual name | Where I look | Default today | Engine | Held today |
|---|---|---|---|---|
| Dispatch strategy (load following, cycle charging) | Studies > Dispatch | none: least cost with full foresight over the week | no | a HOMER user must be told this once |
| Operating reserve as share of load, PV output, wind output | Limits > Reserve | off (empty) | yes | reserve_share_load, _pv, _wind |
| Fast reserve share, response time, duration; spinning reserve response and duration | Limits > Reserve | empty; 10 s, 10 min; 10 min, 60 min | yes | reserve_fast_*, reserve_spinning_* |
| Loss of the largest unit covered (N-1) | Limits > Reliability | off; in the island data 1 spare genset | yes | scuc, genset_redundancy_n |
| Minimum renewable fraction | Limits > CO2 | none | yes | min_renewable_fraction |
| CO2 limit per year; diesel emission factor | Limits > CO2 | none; 0.27 t/MWh | yes | co2_limit_t_per_yr, carrier |
| Diesel minimum load ratio | Network > Diesel > Technical | 30 % in the island data, 0 % in the dispatch | partly | two values for one thing; the island one counts only with island rules or unit commitment on |
| Unit commitment on or off | Studies > Dispatch | off | yes | committable; linearised_uc in the island data |
| Minimum up and down time, start cost | Network > Diesel > Technical, Cost | 0 h, 0 EUR | yes | generator fields |
| Diesel efficiency | Network > Diesel > Technical | 35 % (assumed, a new unit's figure) | yes | sets fuel use and CO2, not the running cost |
| Fuel curve (no-load fuel and slope); O&M per MWh beside a curve | Network > Diesel > Technical, Cost | none: flat 260 EUR/MWh | yes when given | fuel_curve_slope, no_load_fuel, om_cost_per_mwh |
| Fuel price per litre or per MWh of fuel | Network > Diesel > Cost | none (inside the 260 EUR/MWh) | yes when given | fuel_price |
| Engine life in running hours, O&M per running hour | Network > Diesel > Years, Cost | none | yes when given | lifetime_in_running_hours, o_and_m_per_running_hour |
| Diesel governor: droop or isochronous; droop | Network > Diesel > Technical | droop, 4 % | yes | governor, droop_pct |
| Inertia H, largest load step, ramp, start and synchronising time | same | 1.5 s, 50 %, 0.2 p.u./s, 10 s, 5 s (assumed) | yes | island units |
| Battery grid forming (droop or virtual machine), droop, filter time, current limit | Network > Battery > Technical | one stage: droop 2 %, 0.3 s; staged: 1.5 %, 0.316 s; 1.2 p.u. (assumed) | yes | control gfm_droop, droop_pct, tau_f_s, i_max_pu |
| Seconds each grid-forming battery can give its rating; losses of the island held as power | Studies > Faults and islanding | 60 s; 0.025 MW (assumed) | yes | battery_reserve_s, island_loss_mw |
| Events judged in the island | same | load step, trip of any one unit, PV lost; start from a dead bus; planned islanding | yes | E2, E3, E5; E4; E6 |
| Share of grid-forming capacity that must be online | Studies > Faults and islanding | margin 0.1 (assumed) | yes | gfm_margin, k_gfm_min |
| PV and wind control: Q(U) curve, power factor, frequency response P(f) | Network > PV, Wind > Technical | Q(U) with four points, 0.95; no P(f) | yes | gfl_qu, qu_points; gfl_fw fields when chosen |
| Frequency band and RoCoF limit | Studies > Faults and islanding | 47.5 to 51.5 Hz; steady 1 Hz/s, transfer 2 Hz/s over 500 ms (assumed, no grid code) | yes | frequency_limits |
| Fault current with diesels off against relay pickup | Studies > Short circuit | sensitivity 1.5; current limits tried 1.2, 1.5, 2.0 p.u. | yes | relay_sensitivity, i_max_sensitivity_pu, gfl_min_case |
| Battery lowest state of charge, start level, cyclic | Network > Battery > Technical | none, 0, cyclic | yes | storage fields |
| Battery ageing, cycles per year, replacement | Network > Battery > Years | inverter replaced after 10 years; cell wear charged by use in the sizing | yes | battery_wear.py, finance degradation; a hard cap on cycles per year exists only in the data-centre battery specification |
| Reactive limits of a generator, power factor of a load | Network > unit > Technical | empty | yes | q_max_mvar, q_min_mvar, load_pf |
| Good and bad case of failures and repair time; several units failing from one cause | Network > unit > Failures | empty | yes | failures_per_year_good, _bad; joint_unit_failures.py |
| Load priority: which feeder is critical | Network > Load > General | hospital yes, residential no | yes | critical |
| Under-frequency load shedding: stages and trip frequency per load | Studies > Faults and islanding | none | partly | one trip frequency per load can be given (f_trip_hz, read by the frequency study); stages with delays not found |
| Demand response: volume and price | Inputs > Flexibility | 0 %, 0 EUR/MWh | yes | dsr_share_of_load, dsr_price_eur_per_mwh |
| Reliability goal | Limits > Reliability | 3 h per year (assumed) | yes | target_lole_h |
| Value of lost load | Limits > Reliability | 5,000 EUR/MWh | yes | voll |
| Stress weeks | Studies > Reliability | dark still week 0.4 per year (load ×1.05, renewables ×0.1); heat wave 0.2 per year (load ×1.25, ×0.9) | yes | adequacy_stress_scenarios.json |
| Synchronous condenser | Network > add a unit | none | unknown | named once in `_build.py`; not in this template |

### Part A: campus microgrid with a grid connection

| Usual name | Where I look | Default today | Engine | Held today |
|---|---|---|---|---|
| Tie open or closed in normal operation | Network > Grid connection > General | open (availability 0) | yes | subsea_tie p_max_pu; set to 1 for a connected campus |
| Kind of islanding: planned, seamless on a fault, break with UPS bridge | Studies > Faults and islanding | seamless | yes | requirements.scenarios |
| Time the island must be held | same | 24 h (assumed) | yes | sustained_h |
| Storage that carries the ride-through | same | island battery and new battery | yes | ride_through_storage |
| Bridge time until the slowest genset has joined | same | 600 s (assumed) | yes | bridge_s, start_s, sync_s |
| Import and export limit of the contract, non-firm hours | Inputs > Contracts | none | yes | ConnectionAgreement; not set by the template |
| Export allowed or zero export | Network > Grid connection | no export link | yes when added | grid_export role |
| Tariff: energy, demand charge, ratchet | Inputs > Prices | none; mainland 110 EUR/MWh flat | yes | commercial.import_tariff (Tariff, Ratchet) |
| Grid outage rate and duration at the coupling point | Network > Grid connection > Failures | none listed for the tie | yes when given | forced_outage_rate, mean_time_to_repair |
| Fault level and X/R at the coupling point | Network > Grid connection > Technical | none on the mainland bus; 45 MVA on the island bus | yes | eh_sk_mva, poc_xr |
| Resynchronising to the grid: check-sync window, delay | Studies > Faults and islanding | none | no | not found |
| Anti-islanding and loss-of-mains protection settings | Studies > Grid code | none | no | not found |
| Island rules used for sizing, or only reported | Studies > Faults and islanding | used for sizing, in both versions | yes | island_constraints true |

### Part B: the island that is never connected

| Usual name | Where I look | Default today | Engine | Held today |
|---|---|---|---|---|
| No grid at all | Network > Grid connection | the tie and the mainland supply stay in the model, closed off | yes | a real island wants them deleted, not set to 0 |
| Diesel-off operation allowed | Studies > Dispatch | allowed when a grid-forming battery is online | yes | a unit trip that leaves no grid former is reported (n1_no_former) |
| Start from a dead bus with block pickup | Studies > Faults and islanding | not judged for this template | yes, for another kind of islanding | event E4 belongs to "break with UPS bridge"; this template is "seamless" and gives no pickup blocks |
| Black start unit by name, energising feeders and transformers, cold load pickup | same | none | no | not found |
| Fuel tank on the island, hours of autonomy | Limits > Reliability | 24 h (assumed) | not for this template as built | the check (island_fuel.py) runs for gensets that are links fed from a fuel bus with a store; these diesels are plain generators, so it reads "not checked" |
| Time until the next fuel ship | Limits > Reliability | none | shown only | fuel_delivery_h: shown beside the hours the fuel lasts, never counted |
| Delivered fuel price, weather delay of the ship | Network > Fuel store | none | no | not found |
| Excess energy and what takes it (dump load, water, heat) | Results; Network > add a load | none | partly | curtailment is a result; water and heat as needs are planned in spec.md, not in the template |
| Scheduled maintenance of the diesels | Network > Diesel > Failures | none | yes when given | maintenance windows (`services/adequacy/maintenance.py`) |
| Salt, heat and altitude derating | Network > unit > Technical | none | partly | availability series per unit |

## 4. Jobs I would try first (first-click test)

1. Set the operating reserve to my usual shares of load, PV and wind.
2. Set the minimum renewable fraction to 70 % and read the cost against today.
3. Give all three diesels a fuel curve and a minimum load of 40 % from one table.
4. Forbid diesel-off operation and compare the fuel burned.
5. Close the tie (campus use), set 20 MW import and zero export.
6. Change "seamless" to "planned" islanding and see which requirement drops.
7. Enter the tank as 10 days at mean load and a ship every 14 days.
8. Make the new battery a virtual synchronous machine with H 4 s.
9. Find the RoCoF limit and where its value comes from.
10. Mark the harbour feeder as the first to shed at 49.0 Hz.
11. Delete the tie and the mainland for a true island.
12. Ask for one result: frequency after the trip of the largest diesel, 2030, hour with the lowest diesel count.

Today: job 7 needs the diesels rebuilt as links with a fuel store, and the ship is shown, not counted; job 10 has a trip frequency but no stages; job 4 has no switch.

## 5. Results I expect, in depth

- Energy by source per stage; renewable fraction as HOMER defines it; excess energy (MWh and share); diesel-off hours.
- Per diesel: running hours, starts, mean load, hours below minimum load, fuel (litres or MWh), cost per MWh.
- Battery: throughput, equivalent full cycles, hours at the lower and upper limit, state of charge at the start of each island window.
- Reserve: required against held per hour, by unit; the hours it binds and its price.
- Islanding step per hour: step up and down, headroom, RoCoF, nadir, quasi-steady frequency; hours in which the site cannot island and why.
- Events inside the island: largest load step, trip of each unit, loss of the PV; the margin of each.
- Fault level with all diesels on and with none; relay pickup met or not.
- Reliability per stage: hours without supply and energy not served, hospital and residential apart; by cause.
- Money: cost of energy, fuel bill, cost of island capability, cost of seamless transfer; compared with the island as it stands today.
- Every chart with its table, by stage, hour and outage case.

## 6. What would mislead me

1. A week is solved, not a year: seasonal storage, a week without wind and the fuel ship cannot be seen unless the stress weeks are run.
2. Fuel autonomy is shown but reads "not checked" for the diesels as built; 24 hours is in any case not an island's question, which is days until the ship.
3. Minimum diesel load has two values.
4. "Sustained 24 h" reads oddly on an island that is always islanded: the question there is fuel days and the worst week, not a ride-through.
5. The island bus carries a fault level of 45 MVA as an input, though on an island it follows from the units online.
6. The one-stage and the staged version carry different battery settings (droop 2 % and 1.5 %) for the same island.
7. The moment the tie opens is not judged, because the tie is open in every hour: a campus user who closes the tie must be told that this check then starts to count.
