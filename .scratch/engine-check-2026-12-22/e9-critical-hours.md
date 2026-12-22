<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E9 — Which checks miss a failing hour because of the chosen hours

Measured at ac98fd6f. Nothing in the product was changed. The island frequency events (E3-09) are left out.

## Answer

The study judges about 15 of 168 hours per period. The same fault as E3-09 is present in the load flow, transformer, cable and reactive sizing, the investment and its N-1 re-check, the N-1 screen, the voltage-control droop, the island flow, the relays, the UPS bridge and planned islanding.

- On the shipped templates it changes one result: in `eh_datacenter`, the loss of `GENSET_NEW` reads "pass" and overloads the grid transformer in 41 of 168 hours (107.5 % at worst). The template's overall N-1 verdict was already "fail" for other outages.
- No template's transformer, cable or compensation size changes. The templates have one grid transformer and few cables, so the megawatt ranking happens to find the worst hour.
- Small hand cases turn a pass into a fail for all the other checks listed, and buy a transformer, a cable and a capacitor that are too small or missing.

## How the hours are chosen

| Step | Where | What it takes |
|---|---|---|
| Ranking | `gridspine/ranking/campus.py:194` | per period, the 3 highest hours of import, export, consumption, PV plus wind, MW per transformer group, and seven island quantities |
| Grid-connected checks, sizing, investment, droop | `gridspine/drivers/campus_study.py:921`, `:1103`, `:2090` | all chosen hours |
| Island checks | `campus_study.py:471` | only the chosen hours that an island quantity picked |
| N-1 screen | `campus_study.py:2172` | two hours per period: highest and lowest import |

Four causes:

1. **The ranked quantity is not the judged one.** Transformers are judged in MVA and ranked in MW. Cables, bus voltages, reactive power and UPS energy are not ranked at all.
2. **Each quantity is ranked alone.** An hour that is second-worst in two of them (import and battery headroom) can fail and stay out.
3. **The inertia criterion never picks an hour.** `island_hourly` counts a genset by its "spinning" flag when the solve has no unit commitment (`pypsa-gui/backend/services/solver/island.py:2007`), so inertia is the same in every hour. It is flat in all six island templates. The checks count the gensets that run (`gridspine/static/frequency.py:1160`). In `eh_microgrid`, two of the four sets of running diesels (26 of 168 hours) are never judged.
4. **A chosen hour can still be left out of the island checks**, when only a grid-connected quantity picked it. The failing hour 9 of the island hand case is one.

## Results

"Chosen" and "every" are the engine's own results; only the list of hours differs. A: a wrong pass or an undersized asset. B: a wrong figure, same verdict. D: no fault.

| Check | Case | Chosen hours | Every hour | Rank |
|---|---|---|---|---|
| N-1 screen | `eh_datacenter`, loss of GENSET_NEW | pass, 85.6 % | fails in 41 of 168 h, 107.5 % | A |
| N-1 screen | `eh_datacenter`, all outages | fail, 104.0 % | fail, 107.5 % | B |
| N-1 screen | `eh_h2_hub` | fail, 16.0 % loading | fail, 32.4 % | B |
| N-1 screen | `eh_microgrid`, `eh_datacenter_staged` | fail | fail, same outages | D |
| Transformer size | hand case `reactive` | 40 MVA, adequate | 50 MVA, 40 is not adequate | A |
| Transformer size | all 6 templates with a sized transformer group, 4 of them staged | same | same | D |
| Reactive band, compensation | hand case `reactive` | 8.8 of 15.4 Mvar, pass, buys none | 20.4 Mvar, fail, buys 10 Mvar | A |
| Reactive band | `eh_ammonia_staged` | 22.43 Mvar, pass | 22.65 Mvar, pass (limit 27.9) | B |
| Cable loading | hand case `feeder` | 0.135 kA, pass, buys none | 0.415 kA on a 0.3 kA cable, 138 %, fail, buys 2 runs | A |
| Campus voltage | hand case `long_feeder` | 0.941 pu, pass | 0.881 pu, fail | A |
| Voltage, transformer loading | templates | pass | pass; at most 0.12 percentage points of loading and 0.0001 pu apart | D |
| Investment, N-1 re-check | hand case `parallel` | 2 x 40 MVA, pass | needs 2 x 50 MVA and a capacitor; the plant bought at the chosen hours fails | A |
| Voltage-control droop | hand case `droop` | pass | fail, 6.8 Mvar short | A |
| Voltage-control droop | `eh_datacenter` and `_staged`, test droop | fail, 18.1 and 18.3 Mvar short | the same | D |
| Island flow (voltage, loading, viability) | hand case `island` | viable | hour 9 cannot be carried | A |
| Island flow | `eh_h2_hub` | 13 hours not viable, no overload named | 109 hours; a battery overload in 2 of them is a cause never shown | B |
| Island flow | `eh_h2_hub_staged` | 29 hours, battery at 103 % | 202 hours, battery at 115 % | B |
| Island flow | `eh_datacenter_staged` | 6 hours not viable | 52 hours | B |
| Island fault level, at opening | hand case `island` | lowest 3.01 kA | 0.64 kA | A |
| Island fault level, at opening | `eh_microgrid` | highest 4.94 kA | 6.37 kA (the steady case shows 6.37) | B |
| Relays | hand case `island` | sees the fault | blind in hours 18 and 19, when the genset stands | A |
| UPS bridge energy | hand case `island` | 600 s, pass | 60 s of the 120 s needed, fail | A |
| UPS bridge energy | `eh_datacenter` | 636 s, pass | 632 s, pass | B |
| Planned islanding | hand case `island` | possible, 1.8 s | not possible in hour 9, 3 MW short | A |
| Earth reference | six island templates | lost at one bus | the same bus | D |

No shipped template has a relay, the planned scenario or a stated droop, so those rows rest on hand cases. The droop runs use a test profile (4 % slope, 0.5 % deadband).

The N-1 miss was checked a second way, with the sizing load flow and the genset taken out by hand. At the two screened hours GENSET_NEW gives 0 MW, so its loss changes nothing (85.3 % and 85.6 %). At hour 16 it gives 9.2 MW, and its loss takes the transformer from 86.0 % to 104.8 %. Six of the 41 failing hours are already among the 15 chosen; the N-1 screen does not look at them.

## Shortcuts that are safe

- **Grid-connected fault levels and switchgear.** Calculated per period with every installed unit in (`campus_study.py:946`), so no hour is chosen.
- **Island fault levels, relays and earth reference in the "steady" case.** They read only the campus and the set of built units (`gridspine/static/island_hours.py:191`), and that set is the same in every hour of a period. One island hour per period is enough.
- **The highest island fault level.** The units at opening are a subset of the steady ones and every unit adds fault current, so the steady case is the upper limit. Only the lowest level needs the hours.
- **UPS-bridged pickup of the load blocks.** It reads the built gensets and the blocks, not the hour. The bridge energy beside it does depend on the hour.
- **Voltage at the grid connection.** The grid holds it at its set value in this load flow, so it is the same in every hour.
- **Transformer MVA** is safe only behind a transformer with no generation or storage below it and one power factor for all its loads: then MVA = MW / power factor. With generation, MW falls and Mvar does not, so the proof fails.
- **Voltage stability** showed no difference on three templates. It uses the highest import, which is ranked, but this is measured, not proved.

## Proposed fix

One place: `rank_campus` (`campus_study.py:445`), so every later step gets the right hours.

1. Before choosing, run the checks' own functions once at every hour: the intact load flow (MVA per transformer, current per cable, lowest and highest voltage, Mvar at the connection), the island flow, the set of running units, UPS seconds, and the planned take-over. Rank those results beside the present quantities.
2. For each result, keep the worst 3 hours. Keep at least one hour for each different cause of failure and each set of running units. Report how many hours fail in total, not only those shown.
3. Add import plus own output per unit, which ranks the loss of that unit.
4. Let `island_hours` return every chosen hour, and let the N-1 screen use the chosen hours instead of two.

Repairing the inertia column alone (cause 3) is not enough: it does not find a failing hour from causes 1 and 2.

Time, one process: the sizing step took about 0.08 s per hour (13 s for 168 hours, 236 s for the 3090 hours of the concentrator). The island static step took 0.1 to 0.7 s per hour, so a full year needs the results shared between hours with the same inputs, or a two-step screen.

## Not checked

- `eh_ipp_hybrid`: its solve was refused in this harness ("validation_failed"); the cause was not looked for.
- `eh_concentrator_staged`: sizing and voltage stability only; no N-1, no investment.
- N-1 screen of the ammonia, staged hydrogen and staged microgrid templates; investment of the last two.
- Energy of the grid-forming batteries until the gensets join: no template gave a row. The code has the same weakness (hours from cause 2), but it is not measured.
- The joint optimisation (`method="milp"`), harmonic filter balance and the hand-off files, which read the same chosen hours.
- Earth-fault relays: no template and no hand case has one. They read the same hours as the relays above.

## Files

`repro/e9/`: `test_build.py` (solve and prepare a template), `run_all.py` (both runs), `compare.py` (side by side), `look.py` (flat columns, running sets), `extra.py` (second checks), `handcases.py` and its output `handcases.txt`, `compare.txt` (all template figures), `progress.txt` (run times). Put the worktree first in `PYTHONPATH`: this Python also has another checkout installed. `repro/e9/runs/` holds the results.
