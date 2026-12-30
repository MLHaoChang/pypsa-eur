# One template per kind of site (TEMPLATE-MERGE-1)

Owner's rule: one choice per kind of site; growth over the years is an input; the reliability goal holds in every stage; front end and back end are merged, and nothing that only one of two versions covers today is lost.

## Target

| Today | Then |
|---|---|
| `eh_datacenter`, `eh_datacenter_staged` | Data centre |
| `eh_h2_hub`, `eh_h2_hub_staged`, `eh_ammonia_staged` | Hydrogen and ammonia hub (product: hydrogen, ammonia or both) |
| `eh_microgrid`, `eh_microgrid_staged` | Island microgrid |
| `eh_concentrator_staged` | Mining concentrator |
| `eh_ipp_hybrid` | Wind and solar with battery |
| `eh_site` | Your own site |

Inputs: load at the start and at the end, first year, years to plan, number of stages (1 = all built at once), grid connection per stage, reliability goal. The owner's example: 100 to 1,000 MW over 20 years. Existing projects keep opening as they are; no repair code (OLD-PROJECTS-1).

## What only one version covers (read on master 87926ac9; paths under `pypsa-gui/backend/`, `~` = approximate line)

| What | One stage | Several stages | Where |
|---|---|---|---|
| Integrated design | yes | refused | services/integrated_design/engine.py:514, reliability.py:317 |
| Island study, fuel, grid-readiness island rows | yes | refused | services/solver/island.py:170-200, 1140; services/adequacy/grid_readiness.py:2718 |
| AC load flow | yes | refused with stages | services/validation_service.py:401-412 (issue 43 rests half built) |
| Apply a point of the cost and reliability curve | yes | refused | services/adequacy/front_runner.py:343-348 |
| Sizing loop, contingency dispatch, linked periods, rolling horizon | yes | one period or refused | sizing_loop_runner.py:504, solver/contingency_dispatch.py:144, solver/linked_periods.py:128, validation_service.py:1068 |
| Coupling and margin loops | one year | judge the average over the years | coupling_loop_runner.py:833, margin_loop_runner.py:1074 |
| Losses of import and transformer (data centre) | modelled | set to 1.0 | project_templates/eh_templates.py:1286 |
| Investment case rules and chapter (data centre) | missing | yes | services/run_profiles.py:795-853 |
| IT load can be changed | yes | read-only | frontend/src/pages/hubDesign/dcLoadForm.ts:153, 207 |
| Verdict per stage | n/a | yes | services/adequacy/eh_study.py:925-977 |
| Fuel cell, CCGT and gas turbine candidates (data centre) | yes | removed | eh_templates.py:1137-1142, 1281 |

`is_multi_period` and `has_stages` (services/period_utils.py:35-54) are used unevenly, so "one stage" must not simply become a network with one period before the guards are changed.

## Parallel paths to merge

Builders and stagers (eh_templates.py ~1185-1324, eh_staged_hubs.py ~140-240, eh_site.py:473), planning years (eh_templates.py:1050-1102), finance builders, island configuration, run profiles and their levers (run_profiles.py:909-916, 1362), registries keyed by template id, two hydrogen business cases, tiles and forms in the front end.

## Limits that stop the owner's example

3 stages; IT load fixed at 12/24/36 MW; connection 55 MW; grid source 500 MW; transformer 80 MW; new gensets 40 and batteries 30 MW per stage; fuel cell 20 MW; own site up to 500 MW per stage. Priced transformers end at 40 MVA.

Not read: `smoke/`, period support inside the Monte Carlo and ranking engines, report builders, tests.

## Pictures and start pages

`pictures/realistic` and `pictures/drawn`, both made by us (`pictures/source`; sky and ground from Poly Haven, CC0). The hospital carries an H, not a red cross. Design: start page, choice of site, growth form.

## Owner's answers, 30 December

- Pictures: the realistic ones (TEMPLATE-PICTURES-2).
- Time: plan and build after the usage reset of 4 January, right after the five faults that can show a false pass (TEMPLATE-MERGE-2).
- Design (DESIGN-NEXT-1): one start page (projects with picture and state, one way to start), red only for actions, plain words instead of program words, a calmer Expert view. The start page comes with this package; the other three with "clear way through".
