<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-14 The AC power flow takes loads without a reactive value as drawing none, and does not say so

Status: needs-info
Rank: B
Size: S

**What.** A load with no reactive power is solved at power factor 1. Nothing in the check before the run, in its log or on the Load Flow page says so. In all eleven shipped templates that have loads, no load has a value. The campus study takes the same loads at power factor 0.98 and tags that as assumed, so the two load flows of one project rest on different loads.

Two 110 kV buses, line 6 + j40 ohm, load 60 MW, engine equal to an own Newton solver in each row:

| Power factor | Reactive power | Voltage at the load | Loss |
|---|---|---|---|
| 1 (what a missing value gives) | 0 Mvar | 0.946 pu | 1.99 MW |
| 0.98 (the campus study's) | 12.2 Mvar | 0.899 pu | 2.30 MW |
| 0.95 | 19.7 Mvar | 0.867 pu | 2.64 MW |

With a lower limit of 0.90 pu, the first row passes and the second fails.

**Who sees it.** Results > Load Flow: voltages, reactive flows, apparent power and loading, losses.

**Line.** `pypsa-gui/backend/services/ac_pf_service.py` (reads `q_set` as it is), `validation_service.py:_check_stage2_ac_pf` (no check of it).

**Not stated or stated as 0.** Today nothing tells them apart. PyPSA's default for `q_set` is 0, and a saved network leaves out a column that holds defaults only: two loads, one with a typed 0 and one without a value, are the same after saving. A build needs one more column on the load that says where the value comes from, as `s_nom_source` and `p_nom_source` already do for ratings of imported grids.

What an old project does (proposal):

- A value other than 0, or a reactive profile: stated.
- 0, and another load of the same network has a reactive value: stated as 0. Someone gave this network its reactive demands. This covers grids from RAW, DGS and MATPOWER files and the IEEE templates, without a mark in the file.
- 0 for every load of the network: not stated. The default applies, marked "assumed", and the next AC result says so. Stored AC results read out of date.

**The project's AC power flow of the templates does not change.** In all nine energy-hub templates each AC part is a single bus, joined to the others by links. There is no line or transformer in that load flow, so every voltage is 1 and no loading exists, with any reactive demand. (For eight of them it fails anyway: E2-03.) The change matters for networks with lines: drawn by a user, or imported without reactive values.

**The campus study of the templates does change** if the default goes from 0.98 for every load to 0.98 for IT and 0.95 for all others. One selected hour per period, own runs:

| Template | Lowest voltage, pu | Highest transformer loading, % | Reactive power from the grid, Mvar |
|---|---|---|---|
| eh_datacenter | 0.951 to 0.947 | 86.3 to 88.0 | 16.8 to 18.9 |
| eh_datacenter_staged | 0.957 to 0.954 | 92.6 to 93.2 | 18.1 to 19.2 |
| eh_h2_hub | 0.988 to 0.982 | 36.5 to 38.2 | 24.0 to 36.7 |
| eh_h2_hub_staged | 0.990 to 0.985 | 36.6 to 37.8 | 20.3 to 30.5 |
| eh_ammonia_staged | 0.987 to 0.980 | 39.8 to 41.6 | 26.7 to 40.6 |
| eh_microgrid | 0.996 to 0.994 | 4.8 to 7.8 | 1.2 to 1.9 |
| eh_microgrid_staged | 0.993 to 0.988 | 9.2 to 14.9 | 2.3 to 3.7 |
| eh_concentrator_staged | 0.974 to 0.963 | 91.6 to 95.4 | 10.2 to 14.7 |

No row of the grid-code table changes, no transformer becomes too small that was not before, and no compensation is recommended in any case. `eh_ipp_hybrid` has no load.

**Electrolysers and mills are links, not loads.** They have no reactive field. The campus study takes them as loads with a power factor (they are in the table above at 0.95); the project's AC power flow takes them at 0 Mvar. A default for loads alone leaves that difference in five templates and in every hydrogen project.

**Who else reads a load's reactive power:**

| Reader | Today | With one shared function |
|---|---|---|
| Project's AC power flow (`ac_pf_service.py`): voltages, loading, losses | 0 if missing | must use it |
| Converter and STATCOM sizing in the optimisation (`solver/pcs_statcom.py:267`), and its check after the run (`adequacy/sizing_loop_runner.py:791`) | 0 if missing | must use it; sizes and cost of such a project then change |
| Campus draft (`producers/campus.py`) and all that follows from the campus file: outages, fault levels, PSS/E, PowerFactory, EMT files | 0.98 always, a stated value is ignored (E2-17) | must use it |
| MATPOWER export (`routers/io.py:281`) | 0 if missing | must use it, or say "not stated" |
| Load table, properties panel, chat | the typed value | show the value and "assumed" |
| Connection check and connection capacity | own field, 0.98 | not a load of the project; unchanged |
| Assumed ratings of imported grids (`ingest/ratings.py`) | the file's value | unchanged |
| Grid reinforcement | no step in the engine that reads loads was found | - |

**For the owner.** What should a load without a reactive value be?

1. (Recommended) The same default as in the campus study, by load kind (IT 0.98, all others 0.95), also for electrolysers and mills, tagged "assumed" on the page and changeable for the project and for each load. Reason: one project then has one load. Existing AC results change and need a new run.
2. Keep power factor 1, and say on the page and before the run how many loads have no reactive value.
3. Refuse the AC power flow until a power factor is chosen.

**Test.** The table above; the tag on the page.
