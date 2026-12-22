<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# One engine for every site type: inventory and split (package G)

Owner decision GENERIC-1, 22 December 2026. Master 05ac647b. Paths are under `pypsa-gui/backend/` unless they start with `gridspine/` or `frontend/`. Found by searching template names and data-centre words, then reading the lines; nothing was run. The chat tools' texts and the reports were searched, not read in full.

Issue: `issues/02-g-one-engine.md`.

## In short

- **The engines are mostly generic already.** Adequacy simulation, coupling and sizing loops, reliability goal, control strategy, campus file, load flow, finance: no template name in them.
- **The data-centre limits sit around them:** the study chain, the backup sizing, the critical-load names, words on screen, and one wrong export.
- 214 backend lines and about 30 frontend lines name an energy-hub template. 101 of the backend lines are in `services/run_profiles.py`, which is a description per template and may name them.

## Inventory

**G** = generic already, **R** = generic after a refactor, **D** = truly data centre.

| Place | What ties it to the data centre | Class |
|---|---|---|
| `services/study_chain/chat_scope.py`, `run_profiles.DC_CHAIN_TEMPLATES`, `DC_CHAIN_GATES` | refuses every project whose template is not in a list of two | **R** |
| `services/study_chain/record.py`, `feedback*.py`, `lifecycle_cost.py`, `bundle*.py`, `availability.py` | only the module text; stages and fingerprints carry no data-centre fact | **G**, words **R** |
| `services/study_chain/data_gaps.py`, `mix.py` | read `dc_assumed`, `dc_load`; hints say "data-centre load settings" | **R**: the gaps come from the site's own input list |
| `services/study_chain/pq_check.py`, `pq_view.py`, `pq_record.py` | IT load steps, UPS rectifiers and cooling drives as sources | **R** for the check, **D** for the IT load source. Electrolysers and mills need their own source |
| `services/adequacy/dc_backup.py` (1,899 lines) | sizes a backup battery or gensets for the critical load over the autonomy time; refuses other templates (`DC_TEMPLATES`, `project_spec`) | **R**: `size_bess`, `outage_window`, `critical_loads`, `genset_units`, fade and cost take plain numbers. **D**: the setting's place in `dc_load` |
| `services/solver/reserve_products.py` | reserved battery strings through `dc_backup.project_spec` | **R** with the row above |
| `services/adequacy/grid_readiness.py` | `_LOAD_WORDS` by template name | **R**: a word from the site description |
| `gridspine/handoff/campus_bundle.py`, `dc_load_rows` | **writes the IT and UPS electronic load model for every load of every campus**, so also for a hydrogen, ammonia or microgrid site | **R, wrong today**: load model by load kind |
| `services/campus_electrical_service.py`, `services/campus_island_cuts.py`, `dc_layout.py` | the deployment-unit layout; without one the draft is generic | **D**, already optional |
| `services/run_actions.py` | action names `dc_campus_study`, `dc_grid_readiness`, stored in records | **R**: neutral name, old name still read |
| `services/run_gates.py`, `run_gates_concentrator.py`, `run_profiles.py`, `flow_scope.py`, `ic_counterfactual.py`, `results/headline_kpis.py`, `routers/projects.py` | a table or an `if` per template | tables may stay as descriptions; the `if` in `ic_counterfactual.py` and the set in `headline_kpis.py` are **R** |
| `services/dc_time_to_power.py`, `dc_energization_timeline.py`, `services/dc_candidates.py` | staged grid connection, energisation, gas and fuel-cell candidates | **R**, any staged site has these; to be confirmed by reading |
| `flow_scope.NO_VERDICT_TEMPLATES` | three templates that get no reliability verdict | **R**: goes in the same PR as `noVerdict.tsx`, once P11 gives these sites a goal |
| `ic_counterfactual.existing_assets`, `headline_kpis.MICROGRID_TEMPLATES` | name the microgrid templates | **R** |
| `services/process_loss.py` | nothing; expected lost tonnes for one average link outage at a time | **G**, kept as a cross-check of P11 |
| `services/dc_architecture.py` | compares backup and distribution designs (N, N+1, 2N) | **R** for the comparison, **D** for the IT tiers |
| `services/dc_load_*.py`, `dc_it_energy.py`, `dc_cooling_plant.py`, `dc_compute.py`, `dc_rack_breakdown.py`, `dc_hires_*.py`, `dc_workload_shapes.py`, `solver/dc_curtailment.py` | IT load, PUE, cooling, racks, workload | **D** |
| `services/adequacy/critical_feeders.py`, `coupling.py`, `reliability_goal.py`, `control_strategy.py`, `mc.py`, `front.py`, `common_cause.py` | nothing | **G** |
| `harness/workflows/dc-study-chain.md`, `harness/catalogue_tools/study_chain_*.py` | chat workflow for two templates | **R** with the chain |
| `frontend/.../CampusElectricalPanel.tsx` with `useIsDcProject` | one flag for the dips and restart section | **R** |
| `frontend/.../DcBackupSection.tsx`, `DcArchitectureSection.tsx` | the cards of the two backend parts above | **R** with them |
| `frontend/.../DcLoadForm.tsx`, `DcSetupFields.tsx`, `DcLayoutFields.tsx`, `DcCoolingPlant.tsx` | IT load, layout, cooling | **D** |
| `frontend/.../noVerdict.tsx`, `StartCard.tsx`, `NewProjectWizard.tsx` | texts per template | description, may stay; `noVerdict.tsx` goes once P11 gives these sites a goal |

## The generic form

**`services/site_facts.py`: one typed description, the only place that may name a template.** The engine asks it for facts:

| Fact | Used by |
|---|---|
| goals: subject, index, unit, default value, source; several per site | P1, P9a, P11 |
| bought-in product: counts as delivered or not (default not) | P11 |
| units on offer as upgrades, feeders and grid connections included | P5, P6 |
| links that are one physical connection (field `physical_connection` on the link, same text = same connection) | simulation, campus draft, P11 |
| grid-code class of the connection and of each unit, with source | compliance |
| must run as an island: always, on request, never | baseline, compliance |
| loads: kind (IT, cooling, process, residential, hospital, other), critical or not | baseline, backup, load model, words |
| products and their contract; stores that may bridge | goals of P1 and P11 |
| grid: connected, connected with export, absent; staged or not | baseline, compliance |
| input list and where each is edited | data gaps, study chain |
| optional parts present: layout, cooling plant, tiers, stockpile | the **D** modules |

Facts come first from the network and the campus file, then from the template's `eh_template.json`. A project made before this change has no such block: the facts are then derived from its stored template id, so it loads as today. The generic site and an imported network get facts from the network alone.

## Split into small PRs

Every PR shows, for all nine templates, the results before and after: byte-identical, except where a row says otherwise.

| # | What | Size | Needs | Review |
|---|---|---|---|---|
| **G0** | Before-and-after tool: runs solve, reliability, campus study, finance on all templates and compares every number. The concentrator's long solve gets a time budget of its own | S | - | GK A |
| **G1** | `site_facts.py` with its tests for the nine templates, the generic site and an old project; the guard test with today's exceptions counted per file, and the list may only shrink | M | - | GK A, GK app |
| **G2** | Load model by load kind in the PSS/E bundle. **Changes the export of sites without IT load**; the PR lists each | S | G1 | GK GridSpine |
| **G3** | Study chain open to every template: gates, scope and data gaps read the facts. Stages stay. This is the first half of P8 | M | G1, #3059 merged | GK app |
| **G4** | Backup sizing out of `dc_backup.py` into `adequacy/backup_sizing.py`; `dc_backup` keeps the data-centre setting and calls it. `reserve_products.py` follows | M, two PRs | G0, G1 | GK A, finance |
| **G5** | Architecture comparison, time to power, energisation, candidates: generic parts out, data-centre parts stay | M, two PRs | G1 | GK A |
| **G6** | Words and names: screens, reports, chat, action names. Old stored names stay readable, with a test on a file master wrote | M | G1 | UX, GK app |
| **G7** | Cards for backup and architecture on every site with a critical load | M | G4, G5, UX first | UX |

**Order:** G0 and G1 at once, in parallel with P0; they touch no file of P0. G2 next. G3 before P8. G4 before P2 and P5, which need backup and critical load for every site. G5 to G7 beside P6.

**P0 does not wait.** Its `contracts.py` takes the facts as plain fields; G1 fills them for the other sites.

## Guard test

It fails when a template id, or the words data centre, IT load or UPS, appear in engine code outside `site_facts.py`, the template folders and the files marked **D**. Today's hits are stored as a count per file. A higher count fails, a lower one asks to store the new number.
