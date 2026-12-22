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

**Plan sent, no answer yet:** to GK GridSpine (7) `session_01G7qCujsBuAUcS1gJ1jsaHZ`, words to UX (64) `session_01G7qCuiSTqehPvM8WzCxDBb`. No code is written.

1. `gridspine/ingest/campus.py`: optional, untagged `load_kind` on a load unit (it, cooling, offices, process, electrolysis, residential, hospital, other). The draft does not write it.
2. `export_campus_bundle` and `psse_campus` take `load_kinds` (pypsa_name to kind). The campus file wins. The app fills the map from the project's template id, so campus files made earlier keep IT for `it_load`. Put the table in the template folder and the reader in a first `services/site_facts.py`.
3. Only `it` gets parameters. Every other load gets the new status `static` and a note naming its kind, or saying it is not stated.
4. `manifest.json` gets `load_models`. A bundle with `dc_load_models.csv` and without that key is an old one; `_bundles` / `psse_bundles` says so.
5. Screen: `frontend/src/pages/CampusModelAssignment.tsx` (`STATUS`, `noteWords`), tests in `CampusPsseSection.test.tsx`.

Asked of the gatekeeper: (A) cooling and offices static too, (B) an unstated kind static, not IT. Both are my proposal.
Byte pins to re-record: `tests/gridspine/test_campus_bundle.py`, `pypsa-gui/backend/tests/test_campus_psse_declared_plant.py`. Statuses and notes: `tests/gridspine/test_dyr_dc48.py`. #3062 and #3079 also change `campus_bundle.py`; #3081 changes `campus_electrical_service.py`.

## G1, site facts: not started

Field names sent to P0 `session_01G7qCumcygiepC7zhDvnaNW`, not agreed yet: `SiteFacts(site_type, grid, loads, products, goals, has_transformer, has_campus_file, has_island_data)`, `critical_loads` as a property, `LoadFact(component, name, kind, critical)`, `ProductFact(name, unit, contract, stores, store_may_bridge)`; `grid` is connected, connected_export or absent. The goal type is P0's. A missing fact is None.

## Then

G4 (backup sizing, two PRs), then G3 after #3059.
