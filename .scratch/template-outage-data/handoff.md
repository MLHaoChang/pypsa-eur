<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: sourced failure data in the templates (OUTAGE-DATA-1 to -3)

Written 22 December 2026, about 14:15Z. **PR 1 is #3101**, branch `claude/sourced-outage-data`, base master 05ac647b. The gatekeeper's conditions O1 to O9 in full are in this file at commit 968a46a4; the plan for PR 2 with the gatekeeper's answers in full is in it at 6e775788.

## State of PR 1 (#3101)

- **UX's five asks (issuecomment-7952865075) are done:** release note in percent; rate in percent in both lists; "Edit" link on the outage-rate rows, with a write test for link, generator, storage unit and store; "1,178.5 h"; two notes. Both pictures are new.
- **Two recorded states were stale since the first commits, now updated:** `test_flow_filing_complete.py` (two more rows to check in the microgrids) and `test_project_flow.py` (the hybrid plant's assets section says "warning", because its export connection has no source). More of this kind may turn up in CI.
- **Local tests on the new code** (table at the end): the files listed there and no others. CI has to cover the rest.
- Random-order step still to run: `scripts/coord/affected-tests.py --shuffle`.
- **Next:** wait for CI, fix in one push, bring the PR body's test list up to date, send the final head to GK A2 (13) and UX (67); after the gatekeeper's OK to the second pass (16); then `ready for batch <full sha>` to the merge lead.

## Reviews

| Who | Session | State |
|---|---|---|
| GK A2 (13) | session_01G7qCukihwMtV7ajP2tcEjM | wants the final head; (12) found no fault at ec9018dc |
| UX (67) | session_01G7qCujmycTjSmrzEcewJDk | NOT OK at 6e775788, five asks, done; wants the new head; sees PR 3's design before any code |
| Second pass (16) | session_01G7qCumiRrvodJQyEsPM9MB | has source, table and page of every value; gets the head after the gatekeeper's OK |
| Planning lead (6) | session_01G7qCukW1hawXxkvn3ud7Yq | knows the session id of (4); tell it the new one, and when PR 1 and PR 2 are on master |
| Merge lead (6) | session_01G7qCukWLJoRyh4nHLDzqTs | gets `ready for batch <full sha>` |

## Before and after, recommended pack, 2,000 draws (the most allowed)

Before is 05ac647b, after is commit b0fa2cd2, which has the final values. Ranges are the study's own interval. EUE is per study horizon, 18 years in the staged templates.

| Template | LOLE before (h/yr) | LOLE after (h/yr) | EUE before / after (MWh) | Diagram availability before / after |
|---|---|---|---|---|
| Data centre | 62.71 (56.47 to 68.95), fail | 37.06 (30.80 to 43.32), fail | 1711.4 / 785.2 | 0.994487 / 0.997423 |
| Data centre, staged | 50.46 (37.74 to 63.18), fail | 27.46 (17.12 to 37.80), fail | 21609 / 9031 | 0.994487 / 0.997423 |
| Microgrid | 87.60, fail | 1.948, pass | 131.4 / 2.92 | 0.989492 / 0.999315 |
| Microgrid, staged | 87.60, fail | 1.948, pass | 2693.7 / 59.9 | 0.989492 / 0.999315 |
| Hydrogen hub | 1.408 (0.311 to 2.505) | the same | 20.13 / the same | 0 / 0 |
| Hydrogen hub, staged | 0.225 (0.030 to 0.419) | the same | 26.54 / the same | refused: two source buses |
| Ammonia | 0.343 (0.176 to 0.511) | the same | 44.41 / the same | 0 / 0 |
| Concentrator | 0, pass | the same | 0 / 0 | 0 / 0 |
| Hybrid plant | no certificate: the grid cannot be separated | the same | - | refused: no critical bus |

Failure ranking (criticality, EUR per year; the expected unserved energy per year in brackets, MWh):

| Template | Link | Before | After |
|---|---|---|---|
| Data centre | site_transformer | 236,660 (1577.7), first | 97,762 (651.7), second |
| Data centre | grid_import | 122,014 (813.4), second | the same, first |
| Data centre, staged | site_transformer | 188,202 (1254.7), first | 77,744 (518.3), second |
| Data centre, staged | grid_import | 96,883 (645.9), second | the same, first |
| Microgrid | hospital_feeder | 8,761 (58.4) | 195 (1.30) |
| Microgrid, staged | hospital_feeder | 22,025 (146.8) | 490 (3.27) |

The cost curve (stage `frontier`, five shortfall targets) is identical before and after in the five templates that finished. The opt-in `front` stage was not run; O7 says "cost search", so check with the gatekeeper which one is meant.

O2: see issue 02. The shipped staged result does not move; a battery large enough to carry the IT load would read 0.71 ± 0.12 h/yr too low.

Scripts, run from the repo root: `measure.py <backend dir> <out.json> <template> <draws> <stages csv or rbd>` with stages `apply_pack,ens_solve,frontier,mc_certify,fmea_top,assemble`; `show.py <dir of json>`; `o2.py <seed>`. A study takes 20 to 100 s; ammonia and the concentrator take many minutes with several running at once.

## PR 2, OUTAGE-DATA-4: the grid connection

**Owner's answer (22 December): option 1**, one 110 kV breaker and one transformer without a spare, 18.4 h/yr. The hybrid plant has no transformer: breaker only, and import and export fail together. Branch `claude/grid-connection-outage-data`, on top of #3101. **The engine part waits for the gatekeeper's GO**; the template data are built on the branch.

### Plan for the gatekeeper

1. **Library** (`services/adequacy/bop.py`): a row for the 110 kV circuit breaker (1/48 a year, 15 h; Bollen p. 21) and `grid_connection(transformer)`, which puts it in series with the row "transformer above 10 MVA" (1/65, 1,178.5 h). With the transformer 0.03622 failures a year, 509.2 h, 18.40 h/yr; breaker only 0.31 h/yr. The link carries one rate and one mean repair time: the hours are right, the spread of single repairs (15 or 1,178.5 h) is not modelled.
2. **Templates:** both parts in the data centres (132/33 kV), hydrogen hubs and ammonia (220/110) and the concentrator (110/33); breaker only in the hybrid plant (110/110). The site form takes both only above 30 MW, where it builds a 110/20 kV connection; below that "assumed, no source" stays. Where the grid is not at 110 kV the row says the breaker value is for 110 kV. The row also names the range and that the line is not counted. The `grid_supply` rows say that CEER Table 2-18 is Slovenia's transmission grid only.
3. **Hybrid plant** (`sweep.class_b_scan`): today the ranking treats the two meters as two failures and closes one at a time; its Monte Carlo does not run. New: a one-way link tagged `eh_role = grid_import` has as partner any one-way link with exactly the reversed buses. One failure closes both, listed under the import link, named "A and B (one connection)" (`services/adequacy/connection.py`). The partner is not ranked again when it has no failure data or the same as the import; with different data it keeps its own row too. The template puts the data on `grid_import` only. Networks without such a pair give byte-identical results.
4. **Tests:** library and series values; every template's row equals its network; pair closed and restored with its time series; same, missing and different partner data; two-way and parallel links are no partners; drawn hours of the connection alone against 18.40 h/yr; before and after for all nine templates.

Questions to the gatekeeper:
1. Is pairing by tag and reversed buses acceptable? The alternative is an explicit column on the link, with a form field and UX.
2. `test_template_is_feasible_tagged_and_mttr_safe` would name a second exact exception above 168 h: `grid_import` at 509.2 h. Accepted?
3. O7 says "cost search": is the `frontier` stage enough, or is the opt-in `front` stage wanted?

### Measured before the owner's answer

Hours without the connection per year, one 110 kV breaker included (1/48 a year, 15 h): (1) one transformer, IEEE survey, no spare, 18.4, recommended; (2) Kloeppel, 4.3 at 110 kV and 9.3 at 220 kV; (3) IEEE with a spare, 3.3; (4) two transformers, 0.35.

Hours short per year in long runs, ± one standard error:

| Template | Today | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| Data centre, by formula (18.1 + the connection) | 35.6 | 36.5 | 22.4 | 21.4 | 18.4 |
| Data centre, staged | 25.3 ± 2.3 | 29.5 ± 3.2 | 18.0 ± 2.3 | 17.3 ± 2.3 | 16.0 ± 2.2 |
| Hydrogen hub | 2.83 ± 0.11 | 3.50 ± 0.23 | 1.78 ± 0.15 | 0.73 ± 0.09 | 0.10 ± 0.03 |
| Hydrogen hub, staged | 0.23 ± 0.03 | 0.51 ± 0.05 | 0.24 ± 0.03 | 0.08 ± 0.02 | not run |
| Ammonia | 0.33 ± 0.02 | 0.41 ± 0.04 | 0.21 ± 0.03 | 0.07 ± 0.01 | not run |
| Concentrator | 0 | 0 | 0 | not run | not run |

No pass or fail changes. The hydrogen hubs, ammonia and the hybrid plant have no hours goal in their packs. A study at 2,000 draws scatters widely for the single hydrogen hub: 1.41 today where the long run gives 2.83.

- **Condition 1 is measured** (`o2area.py` for the hubs, ammonia and the concentrator, `o2grid.py` for the data centres). With option 1, stores empty instead of full in weeks that begin with the connection out: 0 in both hydrogen hubs and ammonia (the modelled week begins with 24 h of surplus wind, which refills them; checked by hand with one draw), 0.02 ± 0.01 h/yr in the staged data centre, at most 0.12 ± 0.02 in the concentrator, no store in the single data centre. No verdict moves.
- **Condition 2, half done:** the CEER report's Table 2-18 (p. 79) is **Slovenia's transmission grid**, 110 kV and up; the app's `grid_supply` note does not say so and should. Its whole value is 0.066 h/yr, so an overlap with the connection is at most that. The report does not say whether a customer's own substation is counted.
- Conditions 3 to 5 are open.

Constants: `GRID_CONNECTION_FOR`, `GRID_CONNECTION_MTTR_H`; `eh_ipp.py` has its own literals.

## Then

- **PR 3:** a real length field for the hospital feeder that recalculates its rate, because the owner was told the 1 km is editable. `cable_feeder(length_km)` and `hospital_feeder_outage(length_km)` take the length. UX (67) sees the design before any code.
- **After that:** `.scratch/integrated-design/issues/30` on `claude/reliability-network-spec`. Its table of published values needs no product code and can be collected while waiting for a review. Started: `published-values.md` in this folder.

## Test files run on the new code

The two that failed pass in the cases that had failed; the whole files were not run again.

| File | Result | Time |
|---|---|---|
| `tests/test_adequacy_maintenance_store.py` | pass | 99s |
| `tests/test_adequacy_ram_inputs.py` | pass | 103s |
| `tests/test_adequacy_rbd.py` | pass | 80s |
| `tests/test_bess_requirement_pr2.py` | pass | 221s |
| `tests/test_bess_roles.py` | pass | 95s |
| `tests/test_business_case_dc_additions.py` | pass | 68s |
| `tests/test_business_case_dc_preset_cells.py` | pass | 37s |
| `tests/test_business_case_engine.py` | pass | 68s |
| `tests/test_business_case_presets.py` | pass | 83s |
| `tests/test_dc40c_poc_ramp_source.py` | pass | 325s |
| `tests/test_dc_ccgt_candidate.py` | pass | 74s |
| `tests/test_dc_genset_co2.py` | pass | 61s |
| `tests/test_dc_layout.py` | pass | 103s |
| `tests/test_energy_hub_template_staged.py` | pass | 217s |
| `tests/test_flow_assumed_connection_rows.py` | pass | 33s |
| `tests/test_flow_filing_complete.py` | failed, fixed since | 268s |
| `tests/test_harness_loop_notice.py` | pass | 276s |
| `tests/test_island_breakeven_name.py` | pass | 26s |
| `tests/test_project_flow.py` | failed, fixed since | 285s |
| `tests/test_run_intake_grant.py` | pass | 90s |
| `tests/test_study_chain_data_gaps.py` | pass | 37s |
| `tests/test_study_chain_data_request.py` | pass | 35s |
| `tests/test_study_chain_pq_check.py` | pass | 60s |
| `tests/test_study_chain_pq_record.py` | pass | 117s |
| `tests/test_study_chain_pq_view.py` | pass | 98s |
| `tests/test_template_outage_data.py` | pass | 142s |
| `tests/test_u2_wp8b_gate_conditions.py` | pass | 75s |
