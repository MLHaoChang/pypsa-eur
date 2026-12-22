<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Package G: hand-off, 22 December 2026

Inventory: `.scratch/integrated-design/generic.md` on `claude/reliability-network-spec`. Nothing of G has merged; no PR is open.

## G0, before-and-after tool: branch `claude/g0-template-numbers`

- `pypsa-gui/backend/smoke/template_numbers.py`: `collect`, `compare`, `against <ref>`.
- `pypsa-gui/backend/tests/test_template_numbers.py`: tests of the comparison, and `test_collect`, which is skipped unless the tool sets its environment variable.
- **Seen working:** eh_datacenter collected twice from the same code. Of about 129,000 values, 8 differed: 3 paths, 3 object addresses, 2 file hashes. The unit tests passed.
- **Changed after that run, not run since:** `VOLATILE_KEYS` now has `network_path`, `project_dir`, `network_sha256`; the SubNetwork table is left out.
- **Open:** `/api/results/displayed/grid_risk` `binding.data_sha256` still differs between two equal runs. Find out why before ignoring it.
- **Time:** eh_datacenter 108 s with two at once. eh_h2_hub 104 s and eh_microgrid 99 s with three at once, but that was before the result routes were found, so they will take longer. The ammonia solve alone took 131 s with default settings.
- **Not run:** the other 6 templates; `against`; `STUDY` in the test file is unused (the Guided study is not collected yet, although the module text says it is). eh_concentrator_staged is collected on its first period only.
- **To do:** the above, a plan message to GK A2, mutants, mp-code-review, release note, prepush, PR with the run time.

## G2, load model by kind of load: branch `claude/g2-load-model-by-kind` (empty, at master 05ac647b)

**Confirmed by export on 05ac647b** with `g2_export_all.py` (here): every load unit gets the IT/UPS parameters in `dc_load_models.csv`.

| Template | Loads exported as IT load |
|---|---|
| eh_datacenter, eh_datacenter_staged | it_load, cooling, offices |
| eh_microgrid, eh_microgrid_staged | residential, hospital_load |
| eh_h2_hub | electrolyser, process_load |
| eh_h2_hub_staged | electrolyser, electrolyser_new_2035, process_load |
| eh_ammonia_staged | electrolyser, electrolyser_new_2030, electrolyser_new_2035, haber_bosch, process_load |
| eh_concentrator_staged (first period) | crusher, mill_1 to mill_3, flotation, flotation_2035, site_services |
| eh_ipp_hybrid | no load in the template; its export was not run |

The .raw, .dyr, `psse_v35/` and `emt/` carry no IT load model (read in the code).

**Plan answered: GO from both, with the conditions under "Answers" below, which overrule this plan.** Sent to GK GridSpine (7) `session_01G7qCujsBuAUcS1gJ1jsaHZ`, words to UX (64) `session_01G7qCuiSTqehPvM8WzCxDBb`. No code is written.

1. `gridspine/ingest/campus.py`: optional, untagged `load_kind` on a load unit (it, cooling, offices, process, electrolysis, residential, hospital, other). The draft does not write it.
2. `export_campus_bundle` and `psse_campus` take `load_kinds` (pypsa_name to kind). The campus file wins. The app fills the map from the project's template id, so campus files made earlier keep IT for `it_load`. Put the table in the template folder and the reader in a first `services/site_facts.py`.
3. Only `it` gets parameters. Every other load gets the new status `static` and a note naming its kind, or saying it is not stated.
4. `manifest.json` gets `load_models`. A bundle with `dc_load_models.csv` and without that key is an old one; `_bundles` / `psse_bundles` says so.
5. Screen: `frontend/src/pages/CampusModelAssignment.tsx` (`STATUS`, `noteWords`), tests in `CampusPsseSection.test.tsx`.

Gatekeeper's decisions: (A) cooling and offices get no IT/UPS parameters, (B) neither does a load of unstated kind.
Byte pins to re-record: `tests/gridspine/test_campus_bundle.py`, `pypsa-gui/backend/tests/test_campus_psse_declared_plant.py`. Statuses and notes: `tests/gridspine/test_dyr_dc48.py`. #3062 and #3079 also change `campus_bundle.py`; #3081 changes `campus_electrical_service.py`.

## G1, site facts: not started

Field names sent to P0 `session_01G7qCumcygiepC7zhDvnaNW`, not agreed yet: `SiteFacts(site_type, grid, loads, products, goals, has_transformer, has_campus_file, has_island_data)`, `critical_loads` as a property, `LoadFact(component, name, kind, critical)`, `ProductFact(name, unit, contract, stores, store_may_bridge)`; `grid` is connected, connected_export or absent. The goal type is P0's. A missing fact is None.

## Then

G4 (backup sizing, two PRs), then G3 after #3059.

## Answers, received 22 December after the first version of this note

### G2: GK GridSpine (7), GO with L1 to L8

- **L1** The map from load to kind comes from `services/site_facts.py` (G1), the only place that may name a template. No stopgap table elsewhere.
- **L2** One list of kinds with G1; `generic.md` lacks offices and electrolysis. Test that both sides hold the same list.
- **L3** No new status `static`: use `missing`. The note says: static in the .raw, no dynamic model, the kind, and that ride-through of this load is not represented.
- **L4** Key the map by component and name (an electrolyser is a Link). If the campus file cannot tell them apart and names clash, the kind is not stated.
- **L5** Test that every part of a split `it_load` (data-centre layout, same `pypsa_name`) gets kind IT.
- **L6** A load the user renamed or added is not stated, never IT by position or bus. One test.
- **L7** Check in the WECC source whether Fel 0.90 is the IT load alone or a data centre with cooling. If the whole site, say so in the IT row's note. Keep the value, marked assumed.
- **L8** `eh_site` (`critical_load`, `general_load`) is in the per-template test: both not stated. The PR body lists before and after per template and says that cooling and offices change on both data centres.
- The file's own `load_kind` wins; old bundles are known by the missing `load_models` key and never rewritten; .raw, .dyr, v35 and emt bytes do not move. A hand-resolved merge after #3062 or #3079 is a new head.

### G2: UX (64), GO with conditions

1. Chip "Static load", neutral, key "a constant load, with no dynamic model", count "kept static".
2. Expert note, known kind, from one word map: "A cooling load." / "An office load." / "A process load." / "An electrolysis load." / "A residential load." / "A hospital load." / "A load of another kind.", then "The app has no load model for this kind yet, so the load stays static in the .raw." A test fails when the engine has a kind the map lacks.
3. Kind not stated:
   - The Campus file form shows "Load kind" on every load, also when the file has no such key: Not stated, IT, Cooling, Office, Process, Electrolysis, Residential, Hospital, Other. In this PR or one before it.
   - The draft fills the kind where the project knows it, else "Not stated", never guessed.
   - Row note: "Its load kind is not stated, so it stays static in the .raw."
   - One line under the list, Guided and Expert: "The load kind of <name> is not stated, so it is kept as a static load. Choose it in the campus file, then run the study again." Several: "The load kinds of <A and B> are not stated, so they are kept as static loads. Choose them in the campus file, then run the study again." Up to five names, then "and N more" (test at six). Then the link "Campus file >", which stays in the user's mode and sets the Back pill where it leaves the view.
4. Older run: once above all cases, warning colour, only when the run has a load, from a data field and never a text search. One case: "This case was written before an app update. It gives every load data-centre load parameters, also a load that is not IT. Run the study again in the Grid study panel to correct it." Several: "These cases were written before an app update. They give every load data-centre load parameters, also a load that is not IT. Run the study again in the Grid study panel to correct them." A run without a unit list keeps today's sentence alone.
5. README: its status list explains the status; its line on `dc_load_models.csv` says IT loads only. No IT load: neither the file nor the line.
6. Shots, Guided and Expert: a mixed case (IT, electrolysis, not stated), the older run, the form with the list; the mixed case also in dark mode.

UX wants to hear of clashes, and of any other words, before the build.

### Clashes to settle before building G2 (not raised with either reviewer yet)

- **Status:** UX approved a chip "Static load"; the gatekeeper wants the status `missing`, which the screen shows as "No model" in the error colour. Possible way: the engine writes `missing`, and the screen shows "Static load" for a `missing` row of kind load. Needs both.
- **Missing ride-through:** the gatekeeper's note (L3) says it, the UX note (2) does not.
- **Draft:** UX 3 wants the draft to write the kind; the plan the gatekeeper approved leaves drafts byte-identical.
- **Order:** L1 makes G2 depend on the load kinds of G1, so G2 no longer stands alone.

### G1: more facts, from the planning lead (3) `session_01G7qCujLQEB3Fe12NXfvBLA`

Interface questions go to the lead. List: `generic.md`, "The generic form", `claude/reliability-network-spec` @04715f89d9882f0b87f16ecbf061474315aef4b7. Sources: `.scratch/integrated-design/site-types.md`, `claude/integrated-site-types` @6582d3c9d3ced50d9503b795546f657adcc91609.

- Goals: subject, index, unit, default value, source; several per site. Use the names of `INDICES` in `services/integrated_design/contracts.py` on `claude/integrated-design-p0`.
- Defaults, all marked assumed: 3 h/yr for sites with load; 99 % of the contracted yearly amount for hydrogen, ammonia and concentrate (reported as the owner's PRODUCT-GOAL-1; check it in the decisions file); 97 % of the delivery without failures for the hybrid plant. Facts only: no page or engine shows a new goal yet.
- Stores and tanks that may bridge an outage; whether bought-in product counts as delivered (default no).
- Units on offer as upgrades, feeders and grid connections included.
- Links that are one physical connection and fail together (hybrid plant: import and export).
- Must run as an island: always, on request, never.
- Inventory additions: `flow_scope.NO_VERDICT_TEMPLATES` (with `noVerdict.tsx`, not before P11), `ic_counterfactual.existing_assets`, `headline_kpis.MICROGRID_TEMPLATES`.
